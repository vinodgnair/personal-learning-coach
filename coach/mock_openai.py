"""Loopback Chat Completions fixture for exercising the actual Coach HTTP adapter."""
import argparse
import json

from fastapi import FastAPI, HTTPException
import uvicorn

from .config import LOOPBACK
from .text_content import ExplanationInput
from .tutor import EvaluationInput, MockEvaluator

MODEL_ID = "coach-fixture"


def create_mock_app(model_id=MODEL_ID):
    app = FastAPI(title="Coach model fixture", docs_url=None, redoc_url=None)
    evaluator = MockEvaluator()

    @app.get("/v1/models")
    def models():
        return {"object": "list", "data": [{"id": model_id, "object": "model", "owned_by": "coach-fixture"}]}

    @app.post("/v1/chat/completions")
    def chat(payload: dict):
        if payload.get("model") != model_id:
            raise HTTPException(404, "Unknown fixture model")
        try:
            messages = payload["messages"]
            supplied = json.loads(next(message["content"] for message in messages if message["role"] == "user"))
            if "answer" in supplied:
                content = evaluator.evaluate(EvaluationInput(**supplied)).model_dump_json()
            else:
                content = evaluator.explain(ExplanationInput(**supplied))
        except (KeyError, TypeError, ValueError, StopIteration) as error:
            raise HTTPException(422, "Send Coach's Chat Completions request") from error
        return {"id": "chatcmpl-coach-fixture", "object": "chat.completion", "model": model_id,
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": content}}]}

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8011)
    parser.add_argument("--model-id", default=MODEL_ID)
    args = parser.parse_args()
    uvicorn.run(create_mock_app(args.model_id), host=LOOPBACK, port=args.port, proxy_headers=False)


if __name__ == "__main__":
    main()
