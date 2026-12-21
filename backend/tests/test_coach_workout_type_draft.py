from app.services.coach_workout_type_draft import rank_activity_candidates, score_activity


CATALOG = [
    {
        "id": "run",
        "name_ru": "Бег по беговой дорожке",
        "name_en": "Running, treadmill",
        "met_value": 8.0,
    },
    {
        "id": "stretch",
        "name_ru": "Растяжка, лёгкая",
        "name_en": "Stretching, mild",
        "met_value": 2.3,
    },
    {
        "id": "swim",
        "name_ru": "Плавание",
        "name_en": "Swimming",
        "met_value": 6.0,
    },
]


def test_score_prefers_matching_activity() -> None:
    run = score_activity("бег", "Бег по беговой дорожке", "Running, treadmill")
    swim = score_activity("бег", "Плавание", "Swimming")
    assert run > swim
    assert score_activity("растяжка", "Растяжка, лёгкая", "Stretching, mild") > 0


def test_rank_returns_close_names_first() -> None:
    ranked = rank_activity_candidates("растяжка", CATALOG, limit=2)
    assert ranked[0]["id"] == "stretch"
    assert all(item["id"] != "swim" for item in ranked)
