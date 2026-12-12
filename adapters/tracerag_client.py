# -*- coding: utf-8 -*-
"""TraceRAG 被测目标适配层

TraceRAG（Langchain-Chatchat v0.2 二次开发）的知识库问答接口是 SSE 流式的：
    POST /api/chat/knowledge_base_chat
    body: {query, conversation_id, knowledge_base_name, model_name, top_k, prompt_name}
    返回: 逐 token 的 {"answer": "..."}，最后一条 {"docs": ["出处 [1] [file](url)\n\n正文\n\n", ...]}

本模块把它封装成评测平台约定的 qa_func 契约：
    qa_func(case: dict) -> {"answer": str, "contexts": list[str], ...}

与平台自带 demo RAG（app/rag.py）的关键差异：
- 检索结果不含 similarity score，只能拿到 filename + 正文，故检索指标用正文做匹配
- top_k / knowledge_base_name（对应不同 chunk_size 的索引版本）可作为参数透传
- 每次提问使用独立 conversation_id，避免历史对话污染评测结果
"""
import json
import os
import re
import time
import uuid

import requests

# docs 条目的格式：出处 [1] [education.jsonl](http://.../download_doc?...)\n\n正文\n\n
_DOC_HEAD_RE = re.compile(r"^出处\s*\[(\d+)\]\s*\[([^\]]+)\]\(([^)]*)\)")
_NO_DOC_MARK = "未找到相关文档"


class TraceRAGError(RuntimeError):
    """TraceRAG 调用失败（连接、状态码、业务错误码）"""


def parse_docs(raw_docs: list) -> list:
    """把 TraceRAG 的 docs 字符串列表解析成 [{index, file_name, content}]"""
    parsed = []
    for raw in raw_docs or []:
        if not isinstance(raw, str):
            continue
        if _NO_DOC_MARK in raw:
            continue
        head = _DOC_HEAD_RE.match(raw.strip())
        if head:
            idx, file_name, _url = head.groups()
            content = raw.strip()[head.end():].strip()
        else:
            # 格式变动时退化为整段正文，至少不丢内容
            idx, file_name, content = str(len(parsed) + 1), "", raw.strip()
        parsed.append({
            "index": int(idx) if str(idx).isdigit() else len(parsed) + 1,
            "file_name": file_name,
            "content": content,
        })
    return parsed


class TraceRAGClient:
    """TraceRAG HTTP 客户端"""

    def __init__(self, base_url: str = None, timeout: int = 180,
                 default_model: str = None):
        self.base_url = (base_url or os.getenv(
            "TRACERAG_BASE_URL", "http://127.0.0.1:8000")).rstrip("/")
        self.timeout = int(os.getenv("TRACERAG_TIMEOUT", timeout))
        self.default_model = (default_model
                              or os.getenv("TRACERAG_MODEL", "deepseek-api"))
        self._session = requests.Session()

    # ---------- 基础 ----------

    def health(self) -> bool:
        try:
            resp = self._session.get(self.base_url + "/", timeout=5)
            return resp.status_code == 200
        except requests.RequestException:
            return False

    def list_knowledge_bases(self, user_id: str) -> list:
        """列出某用户名下的知识库"""
        url = "%s/api/knowledge-bases/%s" % (self.base_url, user_id)
        resp = self._session.get(url, timeout=20)
        resp.raise_for_status()
        return resp.json().get("knowledge_bases", [])

    # ---------- 核心问答 ----------

    def ask(self, question: str, top_k: int = 3,
            knowledge_base_name: str = "wiki",
            model_name: str = None, prompt_name: str = "knowledge_base_chat",
            conversation_id: str = None) -> dict:
        """调知识库问答，返回 {answer, contexts, sources, latency_ms}"""
        payload = {
            "query": question,
            "conversation_id": conversation_id or ("eval_" + uuid.uuid4().hex[:12]),
            "knowledge_base_name": knowledge_base_name,
            "model_name": model_name or self.default_model,
            "top_k": int(top_k),
            "prompt_name": prompt_name,
        }
        url = self.base_url + "/api/chat/knowledge_base_chat"
        started = time.time()
        answer_parts, raw_docs, code_msg = [], [], None

        try:
            with self._session.post(url, json=payload, stream=True,
                                    timeout=self.timeout) as resp:
                if resp.status_code != 200:
                    raise TraceRAGError(
                        "HTTP %s: %s" % (resp.status_code, resp.text[:300]))

                for raw_line in resp.iter_lines(decode_unicode=False):
                    if not raw_line:
                        continue
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    body = line[5:].strip()
                    if not body or body == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(body)
                    except json.JSONDecodeError:
                        continue

                    if "answer" in chunk:
                        answer_parts.append(chunk["answer"] or "")
                    elif "docs" in chunk:
                        raw_docs = chunk["docs"] or []
                    elif chunk.get("code") not in (None, 200):
                        code_msg = chunk.get("msg") or json.dumps(
                            chunk, ensure_ascii=False)[:200]
        except requests.RequestException as exc:
            raise TraceRAGError("请求失败: %s" % exc) from exc

        if code_msg and not answer_parts:
            raise TraceRAGError("业务错误: %s" % code_msg)
        if not answer_parts and not raw_docs:
            raise TraceRAGError("空响应（无 answer 也无 docs）")

        sources = parse_docs(raw_docs)
        return {
            "answer": "".join(answer_parts).strip(),
            "contexts": [s["content"] for s in sources],
            "sources": sources,
            "latency_ms": int((time.time() - started) * 1000),
            "top_k": int(top_k),
            "knowledge_base_name": knowledge_base_name,
        }

    def retrieve_only(self, question: str, top_k: int = 3,
                      knowledge_base_name: str = "wiki") -> list:
        """只做检索（取 answer 为空的最短路径）：复用 ask 后丢弃生成结果

        注意：TraceRAG 未把 search_docs 注册成 HTTP 接口，无法独立调用检索，
        因此这里仍走问答接口；生成耗时无法省掉，仅作语义清晰用。
        """
        return self.ask(question, top_k=top_k,
                        knowledge_base_name=knowledge_base_name)["sources"]


def make_qa_func(top_k: int = 3, knowledge_base_name: str = "wiki",
                 model_name: str = None, client: TraceRAGClient = None):
    """生成符合评测平台契约的 qa_func

    平台调用方式：qa_func({"id":..., "question":...}) -> {"answer", "contexts"}
    """
    cli = client or TraceRAGClient()
    kb = knowledge_base_name
    k = int(top_k)
    mdl = model_name

    def qa_func(case: dict) -> dict:
        question = case.get("question") or case.get("query") or ""
        result = cli.ask(question, top_k=k, knowledge_base_name=kb,
                         model_name=mdl)
        # 平台只需要这两个键，额外键透传给自定义指标
        return {
            "answer": result["answer"],
            "contexts": result["contexts"],
            "sources": result["sources"],
            "latency_ms": result["latency_ms"],
        }

    qa_func.__name__ = "tracerag_qa_%s_k%d" % (kb, k)
    return qa_func


if __name__ == "__main__":
    # 连通性自测
    client = TraceRAGClient()
    print("health:", client.health())
    try:
        r = client.ask("项目支持哪些功能？", top_k=3, knowledge_base_name="wiki")
        print("answer:", r["answer"][:200])
        print("sources:", [(s["file_name"], len(s["content"])) for s in r["sources"]])
    except TraceRAGError as exc:
        print("调用失败:", exc)
