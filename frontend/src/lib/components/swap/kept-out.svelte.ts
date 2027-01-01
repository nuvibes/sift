import { keptFromSwaps, type RefusalSubject, type SwapRefusal } from './swap';

export class SwapStanding {
	private readonly subject: RefusalSubject;
	private readonly asked = new Set<string>();
	private readonly pressed = new Set<string>();
	private held = $state<Record<string, boolean>>({});

	constructor(subject: RefusalSubject) {
		this.subject = subject;
	}

	ask(id: string): void {
		if (this.asked.has(id)) return;
		this.asked.add(id);
		void keptFromSwaps(this.subject, id)
			.then((state) => {
				if (!this.pressed.has(id)) this.hold(state);
			})
			.catch(() => {});
	}

	allKeptOut(ids: readonly string[]): boolean {
		for (const id of ids) this.ask(id);
		return ids.length > 0 && ids.every((id) => this.held[id] === true);
	}

	mark(state: SwapRefusal | null): void {
		if (state) this.pressed.add(state.id);
		this.hold(state);
	}

	private hold(state: SwapRefusal | null): void {
		if (state) this.held[state.id] = state.kept_out_here;
	}
}
