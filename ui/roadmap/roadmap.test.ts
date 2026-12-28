import { describe, expect, it } from 'vitest';
import { roadmap, type Issue } from './roadmap';
import { blocker, issue, milestone, reply } from './sample';

const numbers = (tickets: Issue[]) => tickets.map((ticket) => ticket.number);

describe('releases', () => {
  it('orders open releases by the numbers in their titles, with done and left counts', () => {
    const { releases } = roadmap(
      reply(
        [milestone('2.10'), milestone('2.9', 'OPEN', 'Pages'), milestone('1.0', 'CLOSED'), milestone('3.0')],
        [issue(1, '2.9', { state: 'CLOSED' }), issue(2, '2.9'), issue(3, '2.10'), issue(4, '1.0', { state: 'CLOSED' })],
      ),
    );
    expect(releases.map((r) => [r.title, r.closed, r.done.length, r.ready.length + r.waiting.length])).toEqual([
      ['1.0', true, 1, 0],
      ['2.9', false, 1, 1],
      ['2.10', false, 0, 1],
      ['3.0', false, 0, 0],
    ]);
    expect(releases[1].description).toBe('Pages');
  });

  it('keeps the tickets of a milestone the list left out', () => {
    const { releases } = roadmap(reply([milestone('2')], [issue(1, '1'), issue(2, '2')]));
    expect(releases.map((r) => [r.title, numbers(r.ready)])).toEqual([
      ['1', [1]],
      ['2', [2]],
    ]);
  });

  it('is empty for a project with no milestones', () => {
    expect(roadmap(reply([]))).toEqual({ releases: [], unplanned: { ready: [], waiting: [] }, next: null });
  });

  it('splits open tickets into those that can start and those waiting on open blockers', () => {
    const { releases } = roadmap(
      reply(
        [milestone('1'), milestone('2')],
        [
          issue(1, '1'),
          issue(2, '1', { blockedBy: [blocker(9, 'CLOSED')] }),
          issue(3, '1', { blockedBy: [blocker(4), blocker(9, 'CLOSED')] }),
          issue(4, '2'),
        ],
      ),
    );
    expect(numbers(releases[0].ready)).toEqual([1, 2]);
    expect(releases[0].waiting.map((w) => [w.ticket.number, w.blockers.map((b) => b.number)])).toEqual([[3, [4]]]);
  });

  it('lists tickets with no milestone as needing a release, and never counts a parent', () => {
    const found = roadmap(
      reply(
        [milestone('1')],
        [issue(1, null), issue(2, '1', { subIssues: 2 }), issue(3, null, { subIssues: 1 })],
        [issue(4, '1', { state: 'CLOSED', subIssues: 1 })],
      ),
    );
    expect(numbers(found.unplanned.ready)).toEqual([1]);
    expect([found.releases[0].done, found.releases[0].ready]).toEqual([[], []]);
    expect(found.next).toBeNull();
  });
});

describe('up next', () => {
  it('names the unblocked ticket of the first release with work that holds up the most open tickets', () => {
    const { next } = roadmap(
      reply(
        [milestone('1'), milestone('2')],
        [
          issue(1, '1', { state: 'CLOSED' }),
          issue(2, '2'),
          issue(3, '2'),
          issue(4, '2', { blockedBy: [blocker(3)] }),
          issue(5, null, { blockedBy: [blocker(3)] }),
          issue(6, '2', { blockedBy: [blocker(2)] }),
          issue(7, '2', { state: 'CLOSED', blockedBy: [blocker(2)] }),
          issue(8, '2', { subIssues: 1, blockedBy: [blocker(2)] }),
        ],
      ),
    );
    expect(next).toMatchObject({ release: '2', ticket: { number: 3 }, holds: 2, tied: [] });
  });

  it('breaks a tie with the lowest number', () => {
    const { next } = roadmap(reply([milestone('1')], [issue(8, '1'), issue(3, '1')]));
    expect(next).toMatchObject({ ticket: { number: 3 }, holds: 0, tied: [8] });
  });

  it('has no ticket when everything in the release is blocked', () => {
    const { next } = roadmap(reply([milestone('1')], [issue(1, '1', { blockedBy: [blocker(2)] }), issue(2, null)]));
    expect(next).toEqual({ release: '1', ticket: null });
  });
});
