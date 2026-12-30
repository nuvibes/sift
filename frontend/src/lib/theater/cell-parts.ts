/* What a cell and the view that draws it hand each other. */

/** One cell's sitting with one file, with how much the server has been told so far. */
export interface CellSitting {
	readonly file: string;
	readonly id: string;
	reported: number | null;
	/** How long the file took to start here, until its first piece carries it (`StartClock`). */
	started: number | null;
	startSent: boolean;
}

/** What a cell has on screen, for a screenshot of it. */
export interface CellPicture {
	video: HTMLVideoElement | null;
	still: HTMLImageElement | HTMLCanvasElement | null;
	stage: HTMLElement | null;
}
