"""h3_local.py — MiniMax H3 on the local machine itself (free, slow, for overnight runs).

NOT SET UP YET. It is registered so the choice is visible; submit() refuses with a clear message.
This is also the smallest example of an engine file: a class named ENGINE that extends Engine.
To build it later: copy the structure of ltx_local.py (a runner under engines_local/ that starts
a ComfyUI test copy, renders and stops it) and reuse lib/engines/h3_graph.py for the workflow.
"""
from lib.engines.base import Engine, EngineError


class ENGINE(Engine):
    paid = False
    ready = False
    note = "Not set up yet: H3 on the local machine needs its models downloaded and an overnight runner."
    prompt_style = "h3_structured"

    def plan(self, project, shot, opts, cast):
        raise EngineError(self.note, stop_batch=True, code="not_ready")
