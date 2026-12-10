"""Shared package inspection helpers for Agent Plugin clients and registration.

Public introspection returns a detached preview. The internal pipeline also keeps
Skill descriptions and digests, the resolved source, and a local package archive
for subsequent import preparation. Local content is snapshotted before inspection
so metadata and a future upload describe the same bytes. Preview uses this same
pipeline, including snapshotting and digesting, but releases the temporary archive
without uploading it. Public import preparation and submission are separate work.
"""
