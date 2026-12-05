"""文本和图文评测器必须沿流式可见边界比较，并计入实际图片字节。"""

import sys

from benchmarks.track_eval import evaluate
from tests.test_track_views import image_part


def test_local_answer_runner_counts_streaming_queries_and_image_bytes(tmp_path):
    script = tmp_path / "answer.py"
    script.write_text(
        "import json,sys\nq=json.load(sys.stdin)\n"
        "assert 'answer' not in q\n"
        "data=str(q['evidence'])\nanswer='yes' if ('Paris' in data or "
        "'image/png' in data) else 'no'\nsys.stdout.write(json.dumps({'answer':answer}))"
    )
    ask = {
        "op": "search",
        "id": "before",
        "track": "text",
        "slice": "stream",
        "answer": "no",
        "payload": {"user_id": "u", "query": "Where does Alice live?"},
    }
    rows = evaluate(
        {
            "answer_argv": [sys.executable, str(script)],
            "events": [
                ask,
                {
                    "op": "add",
                    "payload": {
                        "request_id": "1",
                        "user_id": "u",
                        "session_id": "s",
                        "messages": [{"role": "user", "content": "Alice lives in Paris."}],
                    },
                },
                {**ask, "id": "after", "answer": "yes"},
                {
                    "op": "add",
                    "payload": {
                        "request_id": "2",
                        "user_id": "u",
                        "session_id": "s",
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": "ticket Alpha"},
                                    image_part("red"),
                                ],
                            }
                        ],
                    },
                },
                {
                    "op": "search",
                    "id": "image",
                    "track": "media",
                    "slice": "detail",
                    "answer": "yes",
                    "payload": {"user_id": "u", "query": "ticket Alpha picture"},
                },
            ],
        }
    )
    assert all(r["candidate_correct"] for r in rows["runs"])
    assert rows["slices"]["text/stream"]["n"] == 2
    assert rows["slices"]["media/detail"]["control_image_bytes"] > 0
