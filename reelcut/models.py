from dataclasses import dataclass


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float
    speaker: int | None = None


@dataclass(frozen=True)
class Sentence:
    words: tuple[Word, ...]

    @property
    def start(self) -> float:
        return self.words[0].start

    @property
    def end(self) -> float:
        return self.words[-1].end

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


@dataclass(frozen=True)
class Clip:
    start: float
    end: float
    score: float
    text: str
    ai_score: float | None = None
    reason: str | None = None
    title: str | None = None
    description: str | None = None
    hashtags: tuple[str, ...] = ()

    @property
    def duration(self) -> float:
        return self.end - self.start
