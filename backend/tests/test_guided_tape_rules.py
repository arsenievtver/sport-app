from app.schemas.guided_workout import GuidedBlock
from app.services.guided_tape_rules import REST_QUESTION, rest_problems, tape_problems

ALEX_TEXT = """Беговая разминка 5 мин.
Суставная разминка 5 мин.
Скакалка 1 раунд 2 мин.
Бой с тенью с гантелями 500гр. 1 раун 2 мин.
Упражения на координацию с теннисным мячом 1 раунд 2 мин.
Работа с боксерским мешком 6 раундов по 2 мин.
1раунд, отработка одиночных ударов
2 раунд, отработка двоек
"""


def _interval(title: str, work_sec: int, rest_sec: int, rounds: int = 1) -> GuidedBlock:
    return GuidedBlock(
        kind="interval",
        title=title,
        cue=title,
        work_sec=work_sec,
        rest_sec=rest_sec,
        rounds=[{"cue": title} for _ in range(rounds)],
    )


def test_open_warmup_with_minutes_needs_a_timer() -> None:
    blocks = [
        GuidedBlock(kind="open", title="Беговая разминка", cue="Беговая разминка", rest_sec=60),
        _interval("Суставная разминка", 300, 60),
    ]
    problems = tape_problems("Беговая разминка 5 мин.\nСуставная разминка 5 мин.\nОтдых 1 мин.", blocks)
    assert any("Беговая разминка" in item and "таймер" in item for item in problems)


def test_missing_rest_asks_the_coach() -> None:
    blocks = [_interval("Беговая разминка", 300, 0), _interval("Скакалка", 120, 0)]
    assert rest_problems(ALEX_TEXT, blocks) == [REST_QUESTION]


def test_multi_round_block_needs_rest_after_coach_answered() -> None:
    blocks = [_interval("Мешок", 120, 0, rounds=6)]
    problems = rest_problems(ALEX_TEXT + "\nОтдых 1 мин.", blocks)
    assert any("Мешок" in item for item in problems)


def test_rest_answer_on_its_own_line_counts() -> None:
    blocks = [
        _interval("Беговая разминка", 300, 60),
        _interval("Мешок", 120, 60, rounds=6),
    ]
    assert rest_problems(ALEX_TEXT + "\n1 мин", blocks) == []


def test_timed_blocks_with_rest_pass() -> None:
    blocks = [
        _interval("Беговая разминка", 300, 60),
        _interval("Суставная разминка", 300, 60),
        _interval("Скакалка", 120, 60),
        _interval("Бой с тенью", 120, 60),
        _interval("Координация с теннисным мячом", 120, 60),
        _interval("Работа с боксерским мешком", 120, 60, rounds=6),
    ]
    assert tape_problems(ALEX_TEXT + "\nОтдых 1 мин.", blocks) == []


def test_explicit_no_rest_is_allowed() -> None:
    blocks = [_interval("Мешок", 120, 0, rounds=6)]
    assert rest_problems("Мешок 6 раундов по 2 мин. Без отдыха.", blocks) == []
