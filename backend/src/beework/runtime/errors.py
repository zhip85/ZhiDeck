class RuntimeFailure(Exception):
    """A run failed for a reason the user can be told about; ``code`` is machine readable."""

    def __init__(self, code: str, message: str, stage: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.stage = stage  # the OC stage that failed, when known


class RunCancelled(Exception):
    pass


class RunTimedOut(RuntimeFailure):
    def __init__(self, seconds: int) -> None:
        super().__init__("runtime.timeout", f"运行超过 {seconds} 秒，已停止")


class RunConfirmationRequired(Exception):
    """A write needs the end user's confirmation; the run pauses with enough state to resume the same tool call.

    ``ToolRuntime`` raises this only for a resumable chat (console / employee portal). External channels keep the
    executor's ordinary refusal, because they have no UI to ask through.
    """

    def __init__(self, *, payload: dict, alias: str, arguments: dict, call_index: int | None) -> None:
        super().__init__("tool.confirmation_required")
        self.payload = payload
        self.alias = alias
        self.arguments = arguments
        self.call_index = call_index
        # Filled in by ``run_agent``: the model messages, the calls left in the current assistant turn and its usage.
        self.messages: list | None = None
        self.remaining_calls: list[dict] = []
        self.usage: dict = {}
        self.text = ""
        self.round = 0
