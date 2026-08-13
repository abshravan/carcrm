"""Tests for the frontend's own logic.

Deliberately thin. The screens themselves are verified by driving a browser
against a running stack, because that is the only way to prove a NiceGUI page
renders. What lives here is the plain Python underneath it — the page guards —
where a wrong answer is silent rather than visible.
"""
