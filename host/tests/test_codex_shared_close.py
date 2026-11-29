"""A shared-server Codex TUI is shown and verified, never closed by Dark Army."""
import pytest

from dark_army_daemon import codex_terminal as terminal


@pytest.mark.asyncio
@pytest.mark.parametrize('fault', ['active', 'other_turn', 'unfinished', 'other_path', 'child', 'flags', None])
async def test_server_must_confirm_addressed_completed_turn(fault, tmp_path):
    root = terminal.Root('codex:root', 'root', tmp_path / 'root.jsonl', str(tmp_path))
    thread = dict(id='root', path=str(root.path), cwd=root.cwd, parentThreadId=None,
                  originator='codex-tui', source='vscode', threadSource='user', status={'type': 'idle'})
    turn = dict(id='turn', status='completed')
    if fault == 'active': thread['status'] = {'type': 'active', 'activeFlags': []}
    if fault == 'flags': thread['status'] = {'type': 'idle', 'activeFlags': ['waitingOnApproval']}
    if fault == 'other_turn': turn['id'] = 'new'
    if fault == 'unfinished': turn['status'] = 'inProgress'
    if fault == 'other_path': thread['path'] = '/other.jsonl'
    if fault == 'child': thread['parentThreadId'] = 'parent'
    async def request(method, params):
        assert params['threadId'] == 'root'
        if method == 'thread/read': return {'thread': thread}
        assert method == 'thread/turns/list'
        return {'data': [turn]}
    assert await terminal._server_stopped(request, root, 'turn') is (fault is None)
