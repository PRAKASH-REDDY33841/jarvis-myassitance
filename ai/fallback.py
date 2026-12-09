"""Built-in 100% offline conversational & developer knowledge fallback engine."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from utils.helpers import format_gentle_thank_you_reply, is_thank_you_phrase


_DEV_TOPICS: Dict[str, Tuple[tuple[str, ...], str]] = {
    "python_decorator": (
        ("decorator", "decorators"),
        "A Python decorator wraps a function to add behavior before or after it runs without modifying its source code. Example: `@functools.wraps(fn)` preserves metadata while adding logging, caching (`@lru_cache`), or auth checks.",
    ),
    "python_gil": (
        ("gil", "global interpreter lock"),
        "The GIL (Global Interpreter Lock) in CPython allows only one thread to execute Python bytecode at a time. Use `threading`/`asyncio` for I/O-bound tasks (network, mic, files) and `multiprocessing` for CPU-bound parallelism.",
    ),
    "python_generator": (
        ("generator", "generators", "yield"),
        "A Python generator uses `yield` to produce values lazily one at a time instead of storing an entire list in memory, saving RAM on large streams or files.",
    ),
    "python_list_tuple": (
        ("list vs tuple", "tuple vs list", "difference between list and tuple"),
        "In Python, lists (`[...]`) are mutable (you can append/edit items) while tuples (`(...)`) are immutable, slightly faster, and hashable when containing immutable items (usable as dict keys).",
    ),
    "javascript_closure": (
        ("closure", "closures"),
        "A JavaScript closure is a function that remembers variables from its outer lexical scope even after the outer function has finished returning — commonly used for data privacy, callbacks, and React hooks.",
    ),
    "javascript_event_loop": (
        ("event loop", "async await", "promise", "promises"),
        "JavaScript runs synchronous code on the call stack, then drains the microtask queue (`Promise.then`, `await` continuations) before taking the next macrotask (`setTimeout`, I/O callbacks) via the event loop.",
    ),
    "sql_joins": (
        ("sql join", "inner join", "left join", "joins in sql"),
        "SQL JOINs combine rows across tables: `INNER JOIN` returns matching rows from both tables; `LEFT JOIN` keeps all left-table rows (with NULLs if unmatched); `RIGHT JOIN` keeps all right-table rows.",
    ),
    "sql_index": (
        ("sql index", "database index", "indexing"),
        "A SQL index (typically a B-Tree) speeds up `WHERE`, `JOIN`, and `ORDER BY` lookups by avoiding full-table scans, at the cost of extra disk space and slightly slower `INSERT`/`UPDATE`/`DELETE` writes.",
    ),
    "html_css": (
        ("flexbox", "css grid", "semantic html", "box model"),
        "In CSS, Flexbox (`display: flex`) excels at 1D row/column alignment, while CSS Grid (`display: grid`) handles 2D layouts. The CSS box model wraps content with padding, border, and margin.",
    ),
    "react_hooks": (
        ("react", "usestate", "useeffect", "virtual dom", "hooks"),
        "React builds declarative UI with components and a Virtual DOM diff. `useState` stores component state, `useEffect` synchronizes side effects (API calls, timers), and `useMemo`/`useCallback` avoid unnecessary recalculations.",
    ),
    "interview_prep": (
        ("interview", "dsa", "big o", "time complexity", "coding prep"),
        "For coding interviews: 1) Clarify inputs, edge cases, and constraints first; 2) State a brute-force baseline; 3) Optimize using HashMaps, Two Pointers, Sliding Window, BFS/DFS, or Binary Search; 4) Trace an example and state Big-O time/space complexity.",
    ),
}

_ERROR_EXPLANATIONS: Tuple[Tuple[str, str], ...] = (
    ("modulenotfounderror", "ModuleNotFoundError means Python cannot find an imported package in your active environment. Activate `.venv` and run `pip install <package>`."),
    ("indentationerror", "IndentationError means inconsistent spaces or tabs in a Python block. Use 4 spaces consistently across the file."),
    ("keyerror", "KeyError means you accessed a dictionary key that does not exist. Use `dict.get(key, default)` or check `if key in my_dict` first."),
    ("typeerror", "TypeError means an operation received an incompatible type (for example adding a string to an int, or calling a non-callable object). Print `type(var)` before the failing line."),
    ("valueerror", "ValueError means the type is right (like a string), but the value itself cannot be converted or parsed (like `int('abc')`). Validate inputs before converting."),
    ("attributeerror", "AttributeError means an object does not have that method or property—often because the variable is `None`. Check for `None` before accessing attributes."),
    ("memoryerror", "MemoryError / `mkl_malloc` means RAM or commit memory is tight. Close unused heavy tabs/apps or use a smaller batch/model."),
    ("syntaxerror", "SyntaxError means Python could not parse a line—commonly a missing colon `:`, unclosed parenthesis/quote, or invalid keyword."),
)


class OfflineFallbackAI:
    """Provides deterministic, helpful offline responses when no local LLM is running."""

    def respond(
        self,
        user_text: str,
        history: Optional[List[Dict[str, str]]] = None,
        user_name: str = "",
    ) -> str:
        raw = " ".join(user_text.strip().split())
        lowered = raw.lower()

        # 0. Gratitude / polite closing remarks
        if is_thank_you_phrase(raw):
            return format_gentle_thank_you_reply(user_name)

        # 1. Text summarization ("summarize: <text>" or "summarize this text <text>")
        sum_match = re.match(r"^(?:summarize|summary(?:\s+of)?|tldr)[:\s-]+(.+)$", raw, re.IGNORECASE)
        if sum_match:
            body = sum_match.group(1).strip()
            return self._summarize_text(body)

        # 2. Error message explanations
        for err_key, explanation in _ERROR_EXPLANATIONS:
            if err_key in lowered:
                return explanation

        # 3. Programming & interview topics
        for _topic, (keywords, answer) in _DEV_TOPICS.items():
            if any(kw in lowered for kw in keywords):
                return answer

        # 4. Follow-up context check ("explain more", "give an example", "what did i just ask")
        if history and any(p in lowered for p in ("what did i ask", "earlier", "previous question", "last question")):
            user_turns = [m["content"] for m in history if m.get("role") == "user"]
            if len(user_turns) >= 2:
                return f"Earlier you asked: \"{user_turns[-2]}\"."

        # 5. General programming languages overview
        if any(lang in lowered for lang in ("python", "javascript", "sql", "html", "css", "react")):
            return (
                "I can help with Python, JavaScript, SQL, HTML, CSS, React, error explanations, and interview prep. "
                "Try asking something specific like 'explain Python decorators', 'what is a SQL join', "
                "'explain React useEffect', or paste an error message! "
                "(For full open-ended AI answers offline, you can install Ollama and run `ollama pull llama3.2:3b`.)"
            )

        if any(p in lowered for p in ("ollama", "setup llm", "local ai", "ai model")):
            from ai.ollama_client import OllamaClient

            return OllamaClient.setup_guide()

        # 6. Polite fallback when neither commands nor Ollama matched
        return (
            f"I heard \"{raw}\". No local Ollama LLM is running right now, and that didn't match a built-in command or coding topic. "
            "You can still ask me about Python, JavaScript, SQL, React, coding interviews, paste an error message, "
            "say 'summarize: <text>', or install Ollama (`ollama pull llama3.2:3b`) for full conversational AI."
        )

    @staticmethod
    def _summarize_text(text: str) -> str:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        if len(sentences) <= 2:
            words = text.split()
            if len(words) <= 30:
                return f"Summary: {text}"
            return f"Summary: {' '.join(words[:28])}..."
        return f"Summary ({len(sentences)} sentences → top points): {sentences[0]} {sentences[-1]}"
