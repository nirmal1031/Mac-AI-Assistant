from unittest.mock import patch

from medassist import config
from medassist.core import llm


def test_chat_passes_options_and_strips_extra_message_keys():
    messages = [{"role": "user", "content": "hi", "type": "text"}]
    with patch("ollama.chat", return_value={"message": {"content": "hello"}}) as chat:
        reply = llm.chat(messages, temperature=0.2, num_ctx=2048)

    assert reply == "hello"
    chat.assert_called_once_with(
        model="qwen3.5:9b",
        messages=[{"role": "system", "content": llm.SYSTEM_PROMPT}, {"role": "user", "content": "hi"}],
        options={"temperature": 0.2, "num_ctx": 2048, "num_predict": config.MAX_ANSWER_TOKENS_THINKING},
    )


def test_chat_model_can_be_overridden():
    with patch("ollama.chat", return_value={"message": {"content": ""}}) as chat:
        llm.chat([], temperature=0.5, num_ctx=4096, model="other-model")

    assert chat.call_args.kwargs["model"] == "other-model"
