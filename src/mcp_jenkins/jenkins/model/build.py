from typing import Optional

from pydantic import BaseModel

BUILD_DETAILS_MAX_ACTIONS = 100
BUILD_DETAILS_MAX_CAUSES = 100
BUILD_DETAILS_MAX_CHANGE_SETS = 20
BUILD_DETAILS_MAX_COMMITS = 50
BUILD_DETAILS_MAX_TEXT_LENGTH = 1000


def _records(value: object) -> list[dict]:
    return [record for record in value if isinstance(record, dict)] if isinstance(value, list) else []


class Artifact(BaseModel):
    fileName: str
    relativePath: str
    displayPath: str | None = None


class Build(BaseModel):
    number: int
    url: str

    timestamp: int = None
    duration: int = None
    estimatedDuration: int = None

    building: bool = None
    result: str | None = None

    nextBuild: Optional['Build'] = None
    previousBuild: Optional['Build'] = None


class BuildCause(BaseModel):
    class_: str | None = None
    shortDescription: str | None = None
    upstreamProject: str | None = None
    upstreamBuild: int | None = None


class BuildCommit(BaseModel):
    commitId: str | None = None
    msg: str | None = None


class BuildChangeSet(BaseModel):
    kind: str | None = None
    items: list[BuildCommit]


class BuildDetails(BaseModel):
    number: int
    causes: list[BuildCause]
    changeSets: list[BuildChangeSet]
    causesTruncated: bool
    changeSetsTruncated: bool
    textTruncated: bool

    @classmethod
    def from_jenkins(cls, number: int, data: object) -> 'BuildDetails':
        if not isinstance(data, dict):
            raise ValueError(f'Expected a Jenkins build details object for build #{number}')

        text_truncated = False

        def clip(value: object) -> str | None:
            nonlocal text_truncated
            if not isinstance(value, str):
                return None
            if len(value) > BUILD_DETAILS_MAX_TEXT_LENGTH:
                text_truncated = True
            return value[:BUILD_DETAILS_MAX_TEXT_LENGTH]

        actions = _records(data.get('actions'))
        causes = [cause for action in actions[:BUILD_DETAILS_MAX_ACTIONS] for cause in _records(action.get('causes'))]
        cause_preview = [
            BuildCause(
                class_=clip(cause.get('_class')),
                shortDescription=clip(cause.get('shortDescription')),
                upstreamProject=clip(cause.get('upstreamProject')),
                upstreamBuild=(cause['upstreamBuild'] if type(cause.get('upstreamBuild')) is int else None),
            )
            for cause in causes[:BUILD_DETAILS_MAX_CAUSES]
        ]

        # A Pipeline may have several checkouts. Prefer its plural export if both are present.
        change_sets = data.get('changeSets')
        if not isinstance(change_sets, list):
            singular = data.get('changeSet')
            change_sets = [singular] if isinstance(singular, dict) else []
        change_sets = _records(change_sets)
        change_sets_truncated = len(change_sets) > BUILD_DETAILS_MAX_CHANGE_SETS
        remaining = BUILD_DETAILS_MAX_COMMITS
        change_preview = []
        for change_set in change_sets[:BUILD_DETAILS_MAX_CHANGE_SETS]:
            items = _records(change_set.get('items'))
            change_sets_truncated |= len(items) > remaining
            commits = []
            for item in items[:remaining]:
                commits.append(
                    BuildCommit(
                        commitId=clip(item.get('commitId') or item.get('id')),
                        msg=clip(item.get('msg') or item.get('comment')),
                    )
                )
            if commits:
                change_preview.append(BuildChangeSet(kind=clip(change_set.get('kind')), items=commits))
            remaining -= len(commits)

        return cls(
            number=number,
            causes=cause_preview,
            changeSets=change_preview,
            causesTruncated=(len(actions) > BUILD_DETAILS_MAX_ACTIONS or len(causes) > BUILD_DETAILS_MAX_CAUSES),
            changeSetsTruncated=change_sets_truncated,
            textTruncated=text_truncated,
        )


class BuildReplay(BaseModel):
    scripts: list[str]


# The wfapi URL fields (proceedUrl, abortUrl, redirectApprovalUrl) are deliberately not modeled: they
# embed the input id already URL-encoded, and exposing them invites feeding that encoded segment back
# as input_id, which gets encoded a second time on submission.
class PendingInput(BaseModel):
    id: str

    message: str | None = None
    proceedText: str | None = None

    inputs: list[dict] = []
