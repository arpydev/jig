type State = 'OPEN' | 'CLOSED';

export type Blocker = { number: number; title: string; url: string; state: State };

export type Issue = Blocker & {
  milestone: { title: string; state: State } | null;
  subIssuesSummary: { total: number };
  blockedBy: { nodes: Blocker[] };
};

type Milestone = { title: string; description: string | null; state: State };

export type Page = { data: { repository: { milestones: { nodes: Milestone[] }; issues: { nodes: Issue[] } } } };

export type Split = { ready: Issue[]; waiting: { ticket: Issue; blockers: Blocker[] }[] };

export type Release = Split & { title: string; description: string; closed: boolean; done: Issue[] };

export type Next =
  | { release: string; ticket: null }
  | { release: string; ticket: Issue; holds: number; tied: number[] };

const openBlockers = (issue: Issue) => issue.blockedBy.nodes.filter((blocker) => blocker.state === 'OPEN');

const byNumber = (a: Issue, b: Issue) => a.number - b.number;

const split = (tickets: Issue[]): Split => {
  const open = tickets.filter((ticket) => ticket.state === 'OPEN').sort(byNumber);
  return {
    ready: open.filter((ticket) => !openBlockers(ticket).length),
    waiting: open
      .map((ticket) => ({ ticket, blockers: openBlockers(ticket) }))
      .filter(({ blockers }) => blockers.length),
  };
};

const upNext = (releases: Release[], tickets: Issue[]): Next | null => {
  const current = releases.find((release) => !release.closed && (release.ready.length || release.waiting.length));
  if (!current) return null;
  const holds = (ticket: Issue) =>
    tickets.filter((other) => other.state === 'OPEN' && openBlockers(other).some((b) => b.url === ticket.url)).length;
  const ranked = current.ready.map((ticket) => ({ ticket, holds: holds(ticket) })).sort((a, b) => b.holds - a.holds);
  const [best, ...rest] = ranked;
  if (!best) return { release: current.title, ticket: null };
  const tied = rest.filter((other) => other.holds === best.holds).map((other) => other.ticket.number);
  return { release: current.title, ...best, tied };
};

export const roadmap = (pages: Page[]) => {
  const tickets = pages
    .flatMap((page) => page.data.repository.issues.nodes)
    .filter((issue) => !issue.subIssuesSummary.total);
  const milestones = new Map<string, Milestone>();
  for (const { milestone } of tickets) if (milestone) milestones.set(milestone.title, { ...milestone, description: null });
  for (const milestone of pages[0].data.repository.milestones.nodes) milestones.set(milestone.title, milestone);
  const releases: Release[] = [...milestones.values()]
    .sort((a, b) => a.title.localeCompare(b.title, 'en', { numeric: true }))
    .map(({ title, description, state }) => {
      const own = tickets.filter((ticket) => ticket.milestone?.title === title);
      return {
        title,
        description: description ?? '',
        closed: state === 'CLOSED',
        done: own.filter((ticket) => ticket.state === 'CLOSED').sort(byNumber),
        ...split(own),
      };
    });
  return {
    releases,
    unplanned: split(tickets.filter((ticket) => !ticket.milestone)),
    next: upNext(releases, tickets),
  };
};
