import pytest

from app.schemas.guided_workout import GuidedWorkoutValidationError, parse_guided_blocks
from app.services.guided_workout import pick_scheduled_activity

BOXING = [
    {
        "kind": "interval",
        "title": "Суставная разминка",
        "cue": "Разминка",
        "work_sec": 600,
        "rest_sec": 0,
        "rounds": [{"cue": "Разминка"}],
    },
    {
        "kind": "interval",
        "title": "Прыжки на скакалке",
        "cue": "Скакалка",
        "work_sec": 180,
        "rest_sec": 60,
        "rounds": [{"cue": "Скакалка"}],
    },
    {
        "kind": "interval",
        "title": "Бой с тенью",
        "cue": "Бой с тенью",
        "work_sec": 120,
        "rest_sec": 60,
        "rounds": [{"cue": "Бой с тенью"}],
    },
    {
        "kind": "interval",
        "title": "Мяч, координация",
        "cue": "Мяч, координация",
        "work_sec": 120,
        "rest_sec": 60,
        "rounds": [{"cue": "Мяч, координация"}],
    },
    {
        "kind": "interval",
        "title": "Работа на мешке",
        "cue": "Мешок",
        "work_sec": 120,
        "rest_sec": 60,
        "rounds": [
            {"cue": "Одиночные боковые удары левой и правой рукой после уклона"},
            {
                "cue": (
                    "Повторные удары: апперкот в живот и боковой в голову "
                    "после нырков правой и левой рукой"
                ),
            },
            {"cue": "Двойка: левый прямой, правый прямой, и правый прямой, левый боковой"},
            {
                "cue": (
                    "Левый прямой, правый прямой, отскок назад, "
                    "правый прямой, левый апперкот в корпус"
                ),
            },
            {
                "cue": (
                    "Левый прямой, правый прямой, уклон влево, "
                    "левый апперкот в живот, правый боковой в голову"
                ),
            },
            {
                "cue": "Вольный раунд, первую половину передней рукой",
                "midpoint_cue": "Вторую половину дальней рукой",
            },
            {"cue": "Вольный раунд на две руки"},
        ],
    },
    {
        "kind": "open",
        "title": "Одиночные с мячом",
        "cue": "Одиночные с мячом",
        "rest_sec": 0,
    },
    {
        "kind": "open",
        "title": "Пневматическая груша",
        "cue": "Груша",
        "rest_sec": 0,
    },
]

STRENGTH = [
    {
        "kind": "sets",
        "title": "Подтягивания на перекладине параллельным хватом",
        "cue": "Подтягивания на перекладине параллельным хватом",
        "rest_sec": 120,
        "sets": [{"reps": 10}, {"reps": 10}, {"reps": 10}],
    },
    {
        "kind": "sets",
        "title": "Жим лёжа с гантелями на горизонтальной скамье",
        "cue": "Жим лёжа с гантелями на горизонтальной скамье",
        "rest_sec": 120,
        "sets": [
            {"reps": 15, "load_kg": 20},
            {"reps": 12, "load_kg": 22},
            {"reps": 10, "load_kg": 25},
        ],
    },
    {
        "kind": "sets",
        "title": "Вертикальная рычажная тяга нагружаемая дисками",
        "cue": "Вертикальная рычажная тяга нагружаемая дисками",
        "detail": "Делали вчера",
        "rest_sec": 120,
        "sets": [
            {"reps": 15, "load_kg": 60},
            {"reps": 12, "load_kg": 70},
            {"reps": 10, "load_kg": 80},
        ],
    },
    {
        "kind": "sets",
        "title": "Жимы ногами",
        "cue": "Жимы ногами",
        "rest_sec": 120,
        "sets": [
            {"reps": 15, "load_kg": 150},
            {"reps": 12, "load_kg": 175},
            {"reps": 10, "load_kg": 200},
        ],
    },
    {
        "kind": "sets",
        "title": "Гиперэкстензия",
        "cue": "Гиперэкстензия",
        "rest_sec": 60,
        "sets": [
            {"reps": 15, "load_kg": 10},
            {"reps": 15, "load_kg": 10},
            {"reps": 15, "load_kg": 10},
        ],
    },
    {
        "kind": "sets",
        "title": "Прямое скручивание",
        "cue": "Прямое скручивание",
        "rest_sec": 60,
        "sets": [{"reps": 30}, {"reps": 30}, {"reps": 30}],
    },
]


def test_coach_texts_become_playable_blocks() -> None:
    bag = parse_guided_blocks(BOXING)[4]
    assert bag["work_sec"] == 120
    assert bag["rest_sec"] == 60
    assert len(bag["rounds"]) == 7
    assert bag["rounds"][5]["midpoint_cue"] == "Вторую половину дальней рукой"
    assert "уклон влево" in bag["rounds"][4]["cue"]
    assert "midpoint_cue" not in bag["rounds"][0]
    pullups = parse_guided_blocks(STRENGTH)[0]
    assert pullups["sets"] == [{"reps": 10}, {"reps": 10}, {"reps": 10}]
    bench = parse_guided_blocks(STRENGTH)[1]
    assert bench["sets"][1] == {"reps": 12, "load_kg": 22}


def test_zero_load_is_bodyweight() -> None:
    stored = parse_guided_blocks(
        [
            {
                "kind": "sets",
                "title": "Подтягивания",
                "cue": "Подтягивания",
                "sets": [{"reps": 10, "load_kg": 0}],
            }
        ]
    )
    assert stored[0]["sets"] == [{"reps": 10}]


def test_pick_scheduled_activity_prefers_exact_name() -> None:
    options = [
        ("11111111-1111-1111-1111-111111111111", "Бокс"),
        ("22222222-2222-2222-2222-222222222222", "Бокс спарринг"),
    ]
    assert pick_scheduled_activity("бокс", options) == [options[0]]
    assert pick_scheduled_activity("бокс с", options) == [options[1]]
    assert pick_scheduled_activity("нет", options) == []
    assert pick_scheduled_activity(options[1][0], options) == [options[1]]


def test_interval_needs_rounds() -> None:
    with pytest.raises(GuidedWorkoutValidationError, match="раунд"):
        parse_guided_blocks(
            [
                {
                    "kind": "interval",
                    "title": "Мешок",
                    "cue": "Мешок",
                    "work_sec": 120,
                    "rounds": [],
                }
            ]
        )
