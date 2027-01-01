export class Loop {
	owner = $state<string | null>(null);

	a = $state<number | null>(null);

	b = $state<number | null>(null);

	owns(id: string): boolean {
		return this.owner === id;
	}

	get running(): boolean {
		return this.a !== null && this.b !== null && this.b > this.a;
	}

	get nextAction(): string {
		if (this.a === null) return 'Set the loop start';
		return this.b === null ? 'Set the loop end' : 'Clear the loop';
	}

	mark(id: string, at: number): void {
		if (this.owner !== id) {
			this.owner = id;
			this.a = at;
			this.b = null;
			return;
		}
		if (this.a === null) {
			this.a = at;
			return;
		}
		if (this.b === null) {
			if (at <= this.a) this.a = at;
			else this.b = at;
			return;
		}
		this.a = null;
		this.b = null;
	}

	arm(id: string, from: number, to: number): void {
		if (!(to > from)) return;
		this.owner = id;
		this.a = from;
		this.b = to;
	}

	wrapAt(id: string, at: number): number | null {
		if (!this.owns(id) || !this.running || this.b === null || at < this.b) return null;
		return this.a;
	}

	startFor(id: string): number {
		return this.owns(id) && this.running && this.a !== null ? this.a : 0;
	}

	holds(id: string, from: number, to: number): boolean {
		return this.owns(id) && this.running && this.a === from && this.b === to;
	}

	moveTo(which: 'a' | 'b', at: number): void {
		if (which === 'a') this.a = this.b === null ? at : Math.min(at, this.b);
		else this.b = this.a === null ? at : Math.max(at, this.a);
	}

	watch(id: string): void {
		this.#watchers.set(id, (this.#watchers.get(id) ?? 0) + 1);
	}

	unwatch(id: string): void {
		const left = (this.#watchers.get(id) ?? 0) - 1;
		if (left > 0) this.#watchers.set(id, left);
		else this.#watchers.delete(id);
		if (this.owner === null) return;
		if (this.#pending !== null) clearTimeout(this.#pending);
		this.#pending = setTimeout(() => {
			this.#pending = null;
			if (this.owner !== null && !this.#watchers.has(this.owner)) this.clear();
		}, 0);
	}

	clear(): void {
		if (this.#pending !== null) {
			clearTimeout(this.#pending);
			this.#pending = null;
		}
		this.owner = null;
		this.a = null;
		this.b = null;
	}

	reset(): void {
		this.clear();
		this.#watchers.clear();
	}

	#watchers = new Map<string, number>();

	#pending: ReturnType<typeof setTimeout> | null = null;
}

export const abLoop = new Loop();
