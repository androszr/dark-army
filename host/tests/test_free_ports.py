"""Two workers of one run never hand out the same listener port."""

import pytest

from tests import free_ports


@pytest.mark.parametrize("count", [1, 2, 8, 12, 58])
@pytest.mark.parametrize("offset", [0, 57, 2**32 - 1])
def test_no_two_workers_of_a_run_share_a_block(offset, count):
    walked = [block for index in range(count)
              for block in free_ports._own_blocks(offset, index, count)]
    assert len(walked) == len(set(walked))
    assert all(0 <= block < free_ports.BLOCKS for block in walked)


@pytest.mark.parametrize("start", [0, 490, 499])
def test_the_walk_stays_in_its_own_blocks_wherever_it_starts(monkeypatch, start):
    """Started near the block's end, the walk once ran into the next
    worker's block, and two tests' listeners shared a port."""
    monkeypatch.setattr(free_ports, "_START", start)
    seen = []
    for index in (6, 7):
        mine = free_ports._own_blocks(13, index, 8)
        monkeypatch.setattr(free_ports, "_MINE", mine)
        ports = [free_ports._port_at(step)
                 for step in range(len(mine) * free_ports.BLOCK)]
        assert len(ports) == len(set(ports))
        assert min(ports) >= free_ports.FIRST_PORT
        assert max(ports) <= free_ports.LAST_PORT
        seen.append(set(ports))
    assert not seen[0] & seen[1]


def test_the_ports_handed_out_are_distinct_and_this_workers_own():
    ports = free_ports.free_ports(5) + [free_ports.free_port()]
    assert len(set(ports)) == 6
    assert {(port - free_ports.FIRST_PORT) // free_ports.BLOCK
            for port in ports} <= set(free_ports._MINE)
