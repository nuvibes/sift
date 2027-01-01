import { faultIn, referenceAfter } from '$lib/api/fault';
import type { HistoryPiece } from '$lib/components/common/history';
import {
	pieceOf,
	wordsOf,
	type ToastPiece,
	type ToastWords
} from '$lib/components/common/toast-pieces';
import type { IconName } from '$lib/design/icons';

const DISMISS_AFTER_MS = 4000;

const ERROR_DISMISS_AFTER_MS = 10000;

const MAX_STACKED = 3;

export type ToastTone = 'info' | 'success' | 'error';

const SENTENCE_BREAK = /[.?!]\s/;

export function oneSentence(message: string): boolean {
	return !SENTENCE_BREAK.test(message);
}

function tidy(message: string): string {
	if (!oneSentence(message)) return message;
	if (message.endsWith('...')) return message;
	return message.endsWith('.') ? message.slice(0, -1) : message;
}

function piecesOf(words: ToastWords): { message: string; pieces: HistoryPiece[] } {
	const runs: ToastPiece[] = (typeof words === 'string' ? [words] : words).map((one) =>
		typeof one === 'string' ? { text: one } : one
	);
	const said = runs.map((one) => (one.lead ?? '') + one.text).join('');
	const last = runs[runs.length - 1];
	const cut = last && !last.kind ? said.length - tidy(said).length : 0;
	if (cut > 0) runs[runs.length - 1] = { text: last.text.slice(0, -cut) };
	const pieces = runs.map(pieceOf);
	return { message: said.slice(0, said.length - cut), pieces: pieces.filter((one) => one.text) };
}

function saidOf(words: ToastWords, failure: unknown, partFailure?: unknown) {
	const part = faultIn(partFailure);
	if (part) {
		const runs = typeof words === 'string' ? [words] : words;
		const after = referenceAfter(wordsOf(words), partFailure);
		return { ...piecesOf([...runs, after]), reference: part.reference };
	}
	const fault = faultIn(failure);
	const said = piecesOf(fault?.said ?? words);
	return { ...said, reference: (fault ?? faultIn(said.message))?.reference };
}

interface ToastAction {
	label: string;
	run: () => void;
}

export interface ToastProgress {
	value: number | null;
	max: number;
}

interface Toast {
	id: number;
	message: string;
	tone: ToastTone;
	action?: ToastAction;
	close?: ToastAction;
	progress?: ToastProgress;
	pieces: HistoryPiece[];
	reference?: string;
	icon?: IconName;
}

class Toasts {
	#items = $state<Toast[]>([]);
	#nextId = 0;
	#timers = new Map<number, { handle: ReturnType<typeof setTimeout>; dueAt: number }>();

	#leftOver = new Map<number, number>();

	#held = new Map<number, number>();

	get items(): readonly Toast[] {
		return this.#items;
	}

	show(
		words: ToastWords,
		options: {
			tone?: ToastTone;
			action?: ToastAction;
			close?: ToastAction;
			progress?: ToastProgress;
			icon?: IconName;
			failure?: unknown;
			partFailure?: unknown;
		} = {}
	): number {
		const tone = options.tone ?? 'info';
		const said = saidOf(words, options.failure, options.partFailure);
		const toast: Toast = {
			id: this.#nextId++,
			...said,
			tone,
			action: options.action,
			close: options.close,
			progress: options.progress,
			icon: options.icon
		};

		this.#items = [...this.#items, toast];

		while (this.#items.length > MAX_STACKED) {
			const goes = this.#items.find((toast) => toast.tone !== 'error') ?? this.#items[0];
			this.dismiss(goes.id);
		}

		if (toast.progress === undefined) this.#expire(toast.id, tone);
		return toast.id;
	}

	has(id: number): boolean {
		return this.#items.some((toast) => toast.id === id);
	}

	advance(id: number, progress: ToastProgress, words?: ToastWords): void {
		this.#items = this.#items.map((toast) =>
			toast.id === id
				? { ...toast, progress, ...(words === undefined ? {} : piecesOf(words)) }
				: toast
		);
	}

	settle(
		id: number,
		words: ToastWords,
		tone: ToastTone = 'info',
		failure?: unknown,
		action?: ToastAction
	): void {
		if (!this.#items.some((toast) => toast.id === id)) return;
		this.#items = this.#items.map((toast) =>
			toast.id === id
				? {
						...toast,
						...saidOf(words, failure),
						tone,
						progress: undefined,
						action,
						close: undefined
					}
				: toast
		);
		this.#expire(id, tone);
	}

	hold(id: number): void {
		this.#held.set(id, (this.#held.get(id) ?? 0) + 1);
		if ((this.#held.get(id) ?? 0) > 1) return;
		const running = this.#timers.get(id);
		if (running === undefined) return;
		clearTimeout(running.handle);
		this.#timers.delete(id);
		this.#leftOver.set(id, Math.max(0, running.dueAt - Date.now()));
	}

	release(id: number): void {
		const holds = (this.#held.get(id) ?? 0) - 1;
		if (holds > 0) {
			this.#held.set(id, holds);
			return;
		}
		this.#held.delete(id);
		const left = this.#leftOver.get(id);
		if (left === undefined) return;
		this.#leftOver.delete(id);
		this.#arm(id, left);
	}

	#expire(id: number, tone: ToastTone): void {
		this.#arm(id, tone === 'error' ? ERROR_DISMISS_AFTER_MS : DISMISS_AFTER_MS);
	}

	#arm(id: number, after: number): void {
		const existing = this.#timers.get(id);
		if (existing !== undefined) clearTimeout(existing.handle);
		this.#timers.delete(id);
		if ((this.#held.get(id) ?? 0) > 0) {
			this.#leftOver.set(id, after);
			return;
		}
		this.#timers.set(id, {
			handle: setTimeout(() => this.dismiss(id), after),
			dueAt: Date.now() + after
		});
	}

	dismiss(id: number): void {
		const running = this.#timers.get(id);
		if (running !== undefined) {
			clearTimeout(running.handle);
			this.#timers.delete(id);
		}
		this.#leftOver.delete(id);
		this.#held.delete(id);
		this.#items = this.#items.filter((toast) => toast.id !== id);
	}

	clear(): void {
		for (const running of this.#timers.values()) clearTimeout(running.handle);
		this.#timers.clear();
		this.#leftOver.clear();
		this.#held.clear();
		this.#items = [];
	}
}

export const toasts = new Toasts();
export { DISMISS_AFTER_MS, ERROR_DISMISS_AFTER_MS, MAX_STACKED };
export type { Toast };
