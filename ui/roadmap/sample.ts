import type { Blocker, Issue, Page } from './roadmap';

export const milestone = (title: string, state: 'OPEN' | 'CLOSED' = 'OPEN', description = '') => ({
  title,
  state,
  description,
});

export const blocker = (number: number, state: 'OPEN' | 'CLOSED' = 'OPEN'): Blocker => ({
  number,
  state,
  title: `Ticket ${number}`,
  url: `https://example.test/issues/${number}`,
});

export const issue = (
  number: number,
  release: string | null,
  { blockedBy = [] as Blocker[], state = 'OPEN' as 'OPEN' | 'CLOSED', subIssues = 0, title = `Ticket ${number}` } = {},
): Issue => ({
  number,
  title,
  state,
  url: `https://example.test/issues/${number}`,
  milestone: release === null ? null : { title: release, state: 'OPEN' },
  subIssuesSummary: { total: subIssues },
  blockedBy: { nodes: blockedBy },
});

export const reply = (milestones: ReturnType<typeof milestone>[], ...pages: Issue[][]): Page[] =>
  (pages.length ? pages : [[]]).map((nodes) => ({
    data: { repository: { milestones: { nodes: milestones }, issues: { nodes } } },
  }));
