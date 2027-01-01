type BandName = string;

interface BandHeading {
	name: BandName;
	title?: string;
	label: string;
}

export const BANDS: readonly BandHeading[] = [
	{ name: 'decision', label: 'Waiting for you' },
	{
		name: 'cleanup',
		title: 'Tidying up',
		label: 'Tidying up'
	},
	{
		name: 'log',
		title: "What Sift couldn't read",
		label: "What Sift couldn't read"
	}
] as const;

export function bandsOf<
	T extends {
		name: string;
		band: string;
		pending: boolean;
		group: string | null;
		count: number | null;
	}
>(queues: readonly T[]): { heading: BandHeading; cards: Card<T>[] }[] {
	const known = new Set(BANDS.map((one) => one.name));
	const last = BANDS[BANDS.length - 1];
	const held = new Map<string, Card<T>[]>(BANDS.map((one) => [one.name, []]));
	const byGroup = new Map<string, Card<T>>();
	for (const queue of queues) {
		if (!queue.pending) continue;
		const joined = queue.group ? byGroup.get(queue.group) : undefined;
		if (joined) {
			joined.queues.push(queue);
			joined.count += queue.count ?? 0;
			continue;
		}
		const where = known.has(queue.band) ? queue.band : last.name;
		const card: Card<T> = { lead: queue, queues: [queue], count: queue.count ?? 0 };
		held.get(where)?.push(card);
		if (queue.group) byGroup.set(queue.group, card);
	}
	for (const queue of queues) {
		if (queue.pending || !queue.group) continue;
		byGroup.get(queue.group)?.queues.push(queue);
	}
	return BANDS.map((heading) => ({ heading, cards: held.get(heading.name) ?? [] })).filter(
		(band) => band.cards.length > 0
	);
}

export interface Card<T> {
	lead: T;
	queues: T[];
	count: number;
}

export function counting(card: { queues: { pending: boolean; count: number | null }[] }): boolean {
	return card.queues.some((one) => one.pending && one.count === null);
}

export function unsettledOf(card: { queues: { name: string; settled: boolean }[] }): string[] {
	return card.queues.filter((one) => one.settled === false).map((one) => one.name);
}

export function titleOf<T extends { title: string; group_title?: string | null }>(card: {
	lead: T;
	queues: T[];
}): string {
	if (card.queues.length < 2) return card.lead.title;
	return card.lead.group_title ?? card.lead.title;
}

export function tabsFor<T extends { name: string; group: string | null }>(
	queues: readonly T[],
	here: string
): T[] {
	const mine = queues.find((one) => one.name === here)?.group;
	if (!mine) return [];
	const shared = queues.filter((one) => one.group === mine);
	return shared.length > 1 ? shared : [];
}

export function organizeCrumbs<
	T extends { name: string; title: string; group?: string | null; group_title?: string | null }
>(
	queues: readonly T[],
	queue: string | undefined,
	here: string | undefined,
	title?: string,
	from?: string | null
): { label: string; href?: string }[] {
	const board = { label: 'Organize', href: '/organize' };
	const tab = (here === undefined ? undefined : tabOpenedFrom(queues, queue, from)) ?? queue;
	const named = queues.find((one) => one.name === tab)?.title ?? title;
	const page = groupCrumb(queues, tab);
	if (here === undefined) {
		return named === undefined ? [board] : [board, ...page, { label: named }];
	}
	if (tab === undefined || named === undefined) return [board, { label: here }];
	return [board, ...page, { label: named, href: `/organize/${tab}` }, { label: here }];
}

function groupCrumb<
	T extends { name: string; title: string; group?: string | null; group_title?: string | null }
>(queues: readonly T[], queue: string | undefined): { label: string; href?: string }[] {
	const group = queues.find((one) => one.name === queue)?.group;
	if (!group) return [];
	const lead = queues.find((one) => one.group === group && one.group_title);
	if (!lead) return [];
	return [{ label: lead.group_title as string, href: `/organize/${lead.name}` }];
}

export function tabOpenedFrom<T extends { name: string; group?: string | null }>(
	queues: readonly T[],
	queue: string | undefined,
	from: string | null | undefined
): string | undefined {
	if (!from || from === queue) return undefined;
	const group = queues.find((one) => one.name === queue)?.group;
	const asked = queues.find((one) => one.name === from);
	return group && asked?.group === group ? from : undefined;
}
