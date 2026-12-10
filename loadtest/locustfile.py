"""Locust load test against the gateway (through nginx on port 8080).

Each simulated user asks a random question from eval/questions.json with a short
think time. Run it through loadtest/run_scenarios.sh, or directly:
  locust -f loadtest/locustfile.py --headless -u 25 -r 5 -t 2m --host http://localhost:8080
Use a cache-free stack (REDIS_URL unset) for the main throughput numbers,
otherwise repeated questions are answered from Redis and the figures overstate capacity.
"""

import json
import os
import random
from pathlib import Path

from locust import HttpUser, between, task

QUESTIONS_FILE = Path(os.getenv("QUESTIONS_FILE", Path(__file__).resolve().parents[1] / "eval" / "questions.json"))
QUESTIONS = [q["question"] for q in json.loads(QUESTIONS_FILE.read_text())["questions"]]


class RagUser(HttpUser):
    wait_time = between(0.5, 2.0)

    @task
    def ask(self) -> None:
        question = random.choice(QUESTIONS)
        with self.client.post(
            "/query", json={"question": question}, name="POST /query", catch_response=True
        ) as response:
            if response.status_code == 200:
                response.success()
            elif response.status_code == 503:
                response.failure("upstream unavailable (503)")
            else:
                response.failure(f"HTTP {response.status_code}")
