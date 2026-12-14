import pytest

from app.schemas.guided_workout import GuidedWorkoutValidationError, parse_guided_blocks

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
        "rest_sec": 0,
        "rounds": [{"cue": "Скакалка"}],
    },
    {
        "kind": "interval",
        "title": "Бой с тенью",
        "cue": "Бой с тенью",
        "work_sec": 120,
        "rest_sec": 0,
        "rounds": [{"cue": "Бой с тенью"}],
    },
    {
        "kind": "interval",
        "title": "Мяч, координация",
        "cue": "Мяч, координация",
        "work_sec": 120,
        "rest_sec": 0,
        "rounds": [{"cue": "Мяч, координация"}],
    },
    {
        "kind": "interval",
        "title": "Работа на мешке",
        "cue": "Мешок",
        "detail": "7 раундов по 2 минуты",
        "work_sec": 120,
        "rest_sec": 60,
        "rounds": [
            {"cue": "Боковые после уклона"},
            {"cue": "Апперкот в живот, боковой в голову"},
            {"cue": "Двойка и левый боковой"},
            {"cue": "Отскок, прямой, апперкот в корпус"},
            {"cue": "Уклон, апперкот, боковой"},
            {"cue": "Вольный, передняя рука", "midpoint_cue": "Дальняя рука"},
            {"cue": "Вольный, две руки"},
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
        "title": "Подтягивания",
        "cue": "Подтягивания, параллельный хват",
        "rest_sec": 120,
        "sets": [{"reps": 10}, {"reps": 10}, {"reps": 10}],
    },
    {
        "kind": "sets",
        "title": "Жим лёжа с гантелями",
        "cue": "Жим лёжа",
        "rest_sec": 120,
        "sets": [
            {"reps": 15, "load_kg": 20},
            {"reps": 12, "load_kg": 22},
            {"reps": 10, "load_kg": 25},
        ],
    },
    {
        "kind": "sets",
        "title": "Вертикальная рычажная тяга",
        "cue": "Тяга",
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
        "cue": "Жим ногами",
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
        "cue": "Скручивания",
        "rest_sec": 60,
        "sets": [{"reps": 30}, {"reps": 30}, {"reps": 30}],
    },
]


def test_coach_texts_become_playable_blocks() -> None:
    bag = parse_guided_blocks(BOXING)[4]
    assert bag["work_sec"] == 120
    assert bag["rest_sec"] == 60
    assert len(bag["rounds"]) == 7
    assert bag["rounds"][5]["midpoint_cue"] == "Дальняя рука"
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
