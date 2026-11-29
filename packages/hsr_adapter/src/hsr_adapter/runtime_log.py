"""把外部脚本的同步输出按到达顺序写入托管和账号日志。"""

import asyncio
from collections import deque
from datetime import datetime


class HSRRunLog:
    def __init__(self, script):
        self.script = script
        self.pending = deque()
        self.writer = None

    def write(self, message, record=None):
        stamp = datetime.now().astimezone().strftime("%H:%M:%S")
        lines = [
            f"[{stamp}] {line.strip()}"
            for line in str(message).splitlines()
            if line.strip()
        ]
        if not lines:
            return
        self.pending.append((record, lines))
        if self.writer is None:
            self.writer = asyncio.create_task(self._drain())

    async def _drain(self):
        while self.pending:
            record, lines = self.pending.popleft()
            await self.script.append_log(
                ("\n" if self.script.log else "") + "\n".join(lines)
            )
            if record is not None:
                await record.append_content(*(f"{line}\n" for line in lines))
        self.writer = None

    async def flush(self):
        if self.writer is not None:
            await asyncio.shield(self.writer)
