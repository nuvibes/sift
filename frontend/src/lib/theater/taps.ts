export interface Run {
	key: string;
	count: number;
}

interface Watcher {
	tap(run: Run): void;
	hold(run: Run): void;
	release(run: Run): void;
}

export const HOLD_MS = 300;

export const TAP_MS = 350;

interface Timings {
	holdMs?: number;
	tapMs?: number;
}

interface TapHold {
	down(key: string, repeat?: boolean): void;
	up(key: string): void;
	cancel(): void;
}

export function tapHold(watcher: Watcher, timings: Timings = {}): TapHold {
	const holdMs = timings.holdMs ?? HOLD_MS;
	const tapMs = timings.tapMs ?? TAP_MS;

	let key: string | null = null;
	let count = 0;
	let down = false;
	let held = false;
	let pending: Run | null = null;
	let holdTimer: ReturnType<typeof setTimeout> | undefined;
	let tapTimer: ReturnType<typeof setTimeout> | undefined;

	function forget() {
		clearTimeout(holdTimer);
		clearTimeout(tapTimer);
		key = null;
		count = 0;
		down = false;
		held = false;
		pending = null;
	}

	function settle() {
		clearTimeout(holdTimer);
		clearTimeout(tapTimer);
		if (held && key !== null) {
			const run = { key, count };
			forget();
			watcher.release(run);
			return;
		}
		const waiting = pending;
		forget();
		if (waiting) watcher.tap(waiting);
	}

	return {
		down(pressed, repeat = false) {
			if (repeat) return;
			if (down && pressed === key) return;
			if (key !== null && pressed !== key) settle();
			if (key === null) {
				key = pressed;
				count = 0;
			}
			clearTimeout(tapTimer);
			pending = null;
			count += 1;
			down = true;
			held = false;
			const at = count;
			clearTimeout(holdTimer);
			holdTimer = setTimeout(() => {
				held = true;
				watcher.hold({ key: pressed, count: at });
			}, holdMs);
		},

		up(released) {
			if (released !== key || !down) return;
			down = false;
			clearTimeout(holdTimer);
			if (held) {
				settle();
				return;
			}
			pending = { key: released, count };
			tapTimer = setTimeout(() => {
				const run = pending;
				forget();
				if (run) watcher.tap(run);
			}, tapMs);
		},

		cancel() {
			clearTimeout(holdTimer);
			clearTimeout(tapTimer);
			if (held && key !== null) {
				const run = { key, count };
				forget();
				watcher.release(run);
				return;
			}
			forget();
		}
	};
}
