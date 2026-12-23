"""Describe one issue in full. The command line and assistants get the same facts from here."""

from . import artifacts, continuity, sources, status_updates
from .milestones import Project
from .reports import snapshot
from .storage import Store, description
from .tracker import Feature


def detail(store: Store, feature: Feature, viewer: str, now: float) -> dict:
    """Return everything known about an issue at one moment, in Unix seconds.

    Read the feature and call this inside one transaction, so a concurrent change cannot mix old and
    new facts.
    """
    data = snapshot(feature, "show", now, store.history(feature))
    memberships = Project(store, feature.project).issue_summary(feature)
    if memberships is not None:
        data["milestones"] = memberships
    data["event_count"] = len(feature.events)
    data["commits"] = status_updates.commits(feature.events)
    data["sources"] = sources.issue(store.db, feature, now)
    data["description"] = description(feature)
    data["attachments"] = artifacts.listing(store.db, feature.key)
    if continuity.visible():
        data["resume"] = continuity.summary(feature, data, viewer, now)
    return data
