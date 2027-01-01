export interface CellSitting {
	readonly file: string;
	readonly id: string;
	reported: number | null;
	started: number | null;
	startSent: boolean;
}

export interface CellPicture {
	video: HTMLVideoElement | null;
	still: HTMLImageElement | HTMLCanvasElement | null;
	stage: HTMLElement | null;
}
