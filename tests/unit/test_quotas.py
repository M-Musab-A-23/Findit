from findit.security.quotas import Quotas


def test_answers_quota_is_separate_and_expires():
    now = [0]
    quota = Quotas(lambda:now[0])
    for _ in range(6):
        assert quota.allow("owner","/api/v1/answers")
    assert not quota.allow("owner","/api/v1/answers")
    assert quota.allow("other","/api/v1/answers")
    assert quota.allow("owner","/api/v1/search")
    now[0] = 60
    assert quota.allow("owner","/api/v1/answers")
