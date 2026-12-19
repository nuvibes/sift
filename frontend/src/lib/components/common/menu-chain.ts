/* A menu root tells the rows in it when it closes, so an act held until then (a multi-pick) ends. */

/** What a menu root keeps for `whenClosed`: the waiting calls, run and dropped as it closes. */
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
