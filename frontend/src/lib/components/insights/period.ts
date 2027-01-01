import type { components } from '$lib/api/schema';

import { PERIOD_WORDS } from '$lib/components/insights/words';

export type InsightsPage = components['schemas']['InsightsPage'];
export type InsightsBlock = components['schemas']['InsightsBlock'];
export type Span = InsightsPage['period'];

const SPANS: readonly Span[] = ['all', 'day', 'week', 'month', 'year'];

const DEFAULT_SPAN: Span = 'day';

export interface Place {
	period: Span;
	at: string | null;
}

const DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

function isDay(value: string): boolean {
	const parts = value.match(DAY);
	if (!parts) return false;
	const [year, month, day] = [Number(parts[1]), Number(parts[2]), Number(parts[3])];
	const made = new Date(Date.UTC(year, month - 1, day));
	return made.getUTCMonth() === month - 1 && made.getUTCDate() === day;
}

export function placeOf(url: URL): Place {
	const asked = url.searchParams.get('period');
	const period = SPANS.find((span) => span === asked) ?? DEFAULT_SPAN;
	const at = url.searchParams.get('at');
	return { period, at: period !== 'all' && at !== null && isDay(at) ? at : null };
}

export const INSIGHTS_PATH = '/insights';
export const STATS_PATH = '/insights/stats';

export function addressOf(place: Place, path: string = INSIGHTS_PATH): string {
	const query = new URLSearchParams({ period: place.period });
	if (place.at !== null && place.period !== 'all') query.set('at', place.at);
	return `${path}?${query}`;
}

export function dayAway(iso: string, days: number): string {
	const parts = iso.match(DAY);
	if (!parts) return iso;
	const moved = new Date(Date.UTC(Number(parts[1]), Number(parts[2]) - 1, Number(parts[3]) + days));
	return moved.toISOString().slice(0, 10);
}

export function tabsFor(
	place: Place,
	path: string = INSIGHTS_PATH
): { id: Span; label: string; href: string }[] {
	return SPANS.map((span) => ({
		id: span,
		label: PERIOD_WORDS[span],
		href: addressOf({ period: span, at: place.at }, path)
	}));
}

export function stepsFrom(page: InsightsPage): { earlier: Place | null; later: Place | null } {
	if (page.period === 'all') return { earlier: null, later: null };
	return {
		earlier: { period: page.period, at: dayAway(page.from, -1) },
		later: page.today_is_live ? null : { period: page.period, at: dayAway(page.to, 1) }
	};
}
