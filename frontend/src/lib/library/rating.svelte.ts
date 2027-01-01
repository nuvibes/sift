import { fetchSettingValues, onSettingsSaved } from '$lib/settings-ui/settings';

export const RATING_SCALE_KEY = 'ratings.scale';

const SCALES = [5, 10] as const;
type Scale = (typeof SCALES)[number];

const DEFAULT_SCALE: Scale = 5;

const STORED_MAX = 10;

function asScale(value: unknown): Scale {
	const found = SCALES.find((one) => String(one) === String(value));
	return found ?? DEFAULT_SCALE;
}

export const starred = (count: number) => `${count} ${count === 1 ? 'star' : 'stars'}`;

class RatingScale {
	stars = $state<Scale>(DEFAULT_SCALE);

	#loading: Promise<void> | null = null;

	#discarded = 0;

	load(): Promise<void> {
		if (this.#loading) return this.#loading;
		const asked = this.#discarded;
		this.#loading = (async () => {
			try {
				const values = await fetchSettingValues();
				if (this.#discarded !== asked) return;
				this.stars = asScale(values.get(RATING_SCALE_KEY));
			} catch {}
		})();
		return this.#loading;
	}

	forget(): void {
		this.#discarded += 1;
		this.#loading = null;
		this.stars = DEFAULT_SCALE;
	}

	shown(stored: number | null | undefined): number | null {
		if (stored === null || stored === undefined) return null;
		return this.stars === STORED_MAX ? stored : Math.ceil(stored / 2);
	}

	given(stored: number | null): string {
		const stars = this.shown(stored);
		return stars === null ? 'Cleared the rating on' : `Gave ${starred(stars)} to`;
	}

	already(stored: number | null): string {
		const stars = this.shown(stored);
		return stars === null ? 'No rating to clear' : `Already rated ${starred(stars)}`;
	}

	range(star: number): string {
		return this.stars === STORED_MAX ? String(star) : `${star * 2 - 1}..${star * 2}`;
	}

	said(value: string): string {
		const [low, high = low] = value.split('..').map(Number);
		if (![low, high].every(Number.isInteger)) return value;
		const [first, last] = [this.shown(low), this.shown(high)] as [number, number];
		if (low !== high) {
			return first === last ? starred(first) : `${first} to ${starred(last)}`;
		}
		if (this.stars === STORED_MAX) return starred(low);
		return low % 2 === 0 ? `exactly ${starred(first)}` : starred(low / 2);
	}

	stored(picked: number | null): number | null {
		if (picked === null) return null;
		return this.stars === STORED_MAX ? picked : picked * 2;
	}

	storedQuery(query: string): string {
		if (this.stars === STORED_MAX) return query;
		return query.replace(
			/\brating:(\d+)(?:-(\d+))?(\+?)/gi,
			(_whole, low: string, high: string | undefined, plus: string) => {
				const from = this.stored(Number(low));
				const to = high === undefined ? null : this.stored(Number(high));
				return `rating:${from}${to === null ? '' : `-${to}`}${plus}`;
			}
		);
	}

	isShowing(stored: number | null | undefined, star: number): boolean {
		return this.shown(stored) === star;
	}
}

export const ratingScale = new RatingScale();

onSettingsSaved((saved) => {
	if (RATING_SCALE_KEY in saved) ratingScale.stars = asScale(saved[RATING_SCALE_KEY]);
});
