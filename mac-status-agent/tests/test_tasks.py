from agent.tasks import is_user_task


def test_keywords_and_sustained_cpu_filter():
    assert is_user_task("python3.13", ["/opt/homebrew/bin/python3.13", "math.py"], False)
    assert is_user_task("Runner", ["Runner", "训练.py"], False)
    assert is_user_task("Runner", ["Runner", "training.py"], False)
    assert not is_user_task("Runner", ["Runner", "work.py"], False)
    assert is_user_task("Runner", ["Runner", "work.py"], True)
    assert not is_user_task("Runner", [], True)
    assert not is_user_task("Runner", ["/System/Library/Runner", "train.py"], True)
