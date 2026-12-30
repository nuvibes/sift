/* The end of what has none of its own: a picture or a GIF on a cell rests, and then the cell is told
 * it ended, as an element tells it of a video. */

/**
 * Calls `end` each time `rest` has passed, until the answer is called. More than once, because an
 * end can leave the file where it is (Repeat one), and what the cell is told to do can change after.
 */
export function endsAfter(rest: number, end: () => Promise<void> | void): () => void {
	let letGo = false;
	let timer: ReturnType<typeof setTimeout>;
	const wait = () => {
		timer = setTimeout(async () => {
			await end();
			if (!letGo) wait();
		}, rest);
	};
	wait();
	return () => {
		letGo = true;
		clearTimeout(timer);
	};
}
