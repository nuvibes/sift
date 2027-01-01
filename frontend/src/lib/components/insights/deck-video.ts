import { api } from '$lib/api/client';
import type { RecapCard as Card } from '$lib/library/recaps.svelte';
import { bezier, durationToken, easingToken, motion } from '$lib/shell/motion.svelte';
import { figureWords, saidOf } from '$lib/components/insights/figures';
import { paintCard } from '$lib/components/insights/share-card';

export const FPS = 30;

export const CARD_MS = 3000;

export const TURN = 32;

export interface Held {
	picture: Blob;
	held: number;
}

export interface Moment {
	arrived: number;
	counted: number | null;
}

export function moments(slideMs: number, countMs: number, reduced: boolean): Moment[] {
	const ease = bezier(easingToken('--ease', [0.2, 0, 0, 1]));
	const counts = reduced ? 0 : countMs;
	const beat = reduced ? 0 : slideMs;
	const frames = Math.ceil(((reduced ? slideMs : beat + counts) * FPS) / 1000);
	return Array.from({ length: frames }, (_, frame) => {
		const at = (frame * 1000) / FPS;
		const counting = at - beat;
		return {
			arrived: slideMs > 0 ? ease(Math.min(1, at / slideMs)) : 1,
			counted: counting < 0 ? null : counts > 0 ? ease(Math.min(1, counting / counts)) : 1
		};
	});
}

export function countingOf(card: Card): (counted: number | null) => (final: string) => string {
	const figures = [...(card.figure ? [card.figure] : []), ...card.figures].filter(
		(one) => one.unit !== 'minute_of_day' && one.value > 0
	);
	const finals = new Map(figures.map((one) => [saidOf(one.said, one.value, one.unit), one]));
	return (counted) => (final) => {
		const one = finals.get(final);
		if (!one || counted === null) return one ? '' : final;
		if (counted >= 1) return final;
		return figureWords(Math.round(one.value * counted), one.unit);
	};
}

function jpeg(canvas: HTMLCanvasElement): Promise<Blob | null> {
	return new Promise((settle) => {
		try {
			canvas.toBlob((blob) => settle(blob), 'image/jpeg', 0.9);
		} catch {
			settle(null);
		}
	});
}

function frame(card: HTMLCanvasElement, ground: string, arrived: number, reduced: boolean) {
	const canvas = document.createElement('canvas');
	canvas.width = card.width;
	canvas.height = card.height;
	const context = canvas.getContext('2d');
	if (context === null) return null;
	context.fillStyle = ground;
	context.fillRect(0, 0, canvas.width, canvas.height);
	context.globalAlpha = arrived;
	const across = reduced ? 0 : (1 - arrived) * TURN * (card.width / 360);
	context.drawImage(card, across, 0);
	return canvas;
}

export async function filmCard(
	element: HTMLElement,
	card: Card,
	ground: string
): Promise<Held[] | null> {
	const reduced = motion.reduced;
	const slideMs = motion.duration(durationToken('--dur-slow', 320));
	const steps = moments(slideMs, durationToken('--dur-ambient', 600), reduced);
	const counting = countingOf(card);
	const out: Held[] = [];
	let painted: { counted: number | null; canvas: HTMLCanvasElement } | null = null;
	for (const step of [...steps, { arrived: 1, counted: 1 }]) {
		if (painted === null || painted.counted !== step.counted) {
			const canvas = await paintCard(element, counting(step.counted));
			if (canvas === null) return null;
			painted = { counted: step.counted, canvas };
		}
		const drawn = frame(painted.canvas, ground, step.arrived, reduced);
		const picture = drawn ? await jpeg(drawn) : null;
		if (picture === null) return null;
		out.push({ picture, held: 1 });
	}
	out[out.length - 1].held = Math.max(1, Math.round((CARD_MS * FPS) / 1000) - steps.length);
	return out;
}

export function filmOf(frames: readonly Held[]): Blob {
	const parts: BlobPart[] = [];
	for (const one of frames) {
		const head = new DataView(new ArrayBuffer(6));
		head.setUint32(0, one.picture.size);
		head.setUint16(4, one.held);
		parts.push(head.buffer, one.picture);
	}
	return new Blob(parts, { type: 'application/octet-stream' });
}

export function filmName(period: string): string {
	return `recap-${period.replace(/[^a-z0-9-]+/gi, '-')}.mp4`;
}

export function filmed(period: string): boolean {
	const kind = period.split(':')[0];
	return kind === 'year' || kind === 'month';
}

export function encodeFilm(recapId: string, film: Blob): Promise<Blob> {
	const form = new FormData();
	form.set('frames', film, 'frames');
	return api.postForFile(`/insights/recaps/${encodeURIComponent(recapId)}/video`, { body: form });
}
