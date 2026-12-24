/* How many changes this tab has been told of. A read asked after one is never handed the answer
   to a read sent before it (`request`). */

let told = 0;

/** This tab was told that something changed: by the feed, or by a write of its own. */
export function toldOfAChange(): void {
	told += 1;
}

/** What a read keeps of when it was sent. */
export function toldSoFar(): number {
	return told;
}
