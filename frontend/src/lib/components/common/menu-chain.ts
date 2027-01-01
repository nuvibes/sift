export function menuClosings(): { whenClosed: (then: () => void) => void; closed: () => void } {
	let waiting: (() => void)[] = [];
	return {
		whenClosed: (then) => void waiting.push(then),
		closed: () => {
			const due = waiting;
			waiting = [];
			for (const then of due) then();
		}
	};
}
