// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * The signed-in User's own messages: the unread count the envelope wears, and the list its panel
 * draws a first few at a time. Read again on the `messageChanges` bell, which the server rings for
 * this User alone; the words are the server's, built for this reader when they are read.
 */

import { api, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { readTo } from '$lib/api/read-to';
import { FIRST_FEW, stepFrom } from '$lib/components/common/first-few';
import { messageChanges, mine } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { requestNow, saidDeclined } from '$lib/swap/bell-answers';
import { MESSAGES } from './messages-words';

export type Message = components['schemas']['MessageOut'];
type MessagesPage = components['schemas']['MessagesPage'];
type UnreadCount = components['schemas']['UnreadCount'];

/** Where the list stands: never asked, on its way, drawn, or failed to arrive. */
export type ListState = 'idle' | 'reading' | 'read' | 'failed';

/** What the envelope and its panel need: the live store, or a stand-in in the DESIGN GALLERY. */
export interface InboxLike {
	readonly unread: number;
	readonly messages: readonly Message[];
	readonly total: number;
	readonly state: ListState;
	/** What was caught where the state is `failed`, for the problem line. */
	readonly failure?: unknown;
	open(): Promise<void>;
	close(): void;
	more(): Promise<void>;
	fewer(): void;
	press(message: Message): Promise<void>;
	remove(message: Message): Promise<void>;
	answer(message: Message, action: string): Promise<void>;
	readAll(): Promise<void>;
}

/** The swap request a message is about, by the piece that leads to it. */
export function requestOf(message: Message): string | null {
	return message.pieces.find((one) => one.kind === 'swap_request')?.id ?? null;
}

export class Inbox implements InboxLike {
	unread = $state(0);
	messages = $state<Message[]>([]);
	total = $state(0);
	state = $state<ListState>('idle');
	failure = $state<unknown>(null);

	#open = false;
	#started = false;
	/** How many rows the panel is open to, the ones on their way included. */
	#wanted = FIRST_FEW;
	/** Raised by each read, so one overtaken by a newer is dropped. */
	#asked = 0;

	/** Start following for this tab: the count now, and again on every bell. */
	follow(): void {
		if (this.#started) return;
		this.#started = true;
		messageChanges.subscribe(() => void this.again());
		// What this User may see moved: a message about a thing shared widely is shown once its
		// files are filed, after the press that wrote it.
		mine.subscribe(() => void this.again());
		void this.count();
	}

	/** Read the count, and the shown rows too while the panel is open. */
	async again(): Promise<void> {
		if (this.#open) await this.#read(0, true);
		else await this.count();
	}

	async count(): Promise<void> {
		try {
			this.unread = (await api.get<UnreadCount>('/messages/unread')).unread;
		} catch {
			// The next bell asks again; a count that failed keeps the last one it had.
		}
	}

	async open(): Promise<void> {
		this.#open = true;
		if (this.state !== 'read') this.state = 'reading';
		this.#wanted = FIRST_FEW;
		await this.#read(0, true);
	}

	close(): void {
		this.#open = false;
		this.fewer();
	}

	/** The next few, after the ones shown. */
	async more(): Promise<void> {
		const shown = this.messages.length;
		this.#wanted = shown + stepFrom(shown);
		await this.#read(shown, false);
	}

	/** Back to the first few. */
	fewer(): void {
		this.#wanted = FIRST_FEW;
		this.messages = this.messages.slice(0, FIRST_FEW);
	}

	/** Reads from `from` as far as the panel is open to. */
	async #read(from: number, replace: boolean): Promise<void> {
		const ask = (this.#asked += 1);
		try {
			const page = await readTo(
				async (offset, limit) => {
					const answer = await api.get<MessagesPage>('/messages', { query: { offset, limit } });
					return { ...answer, items: answer.messages };
				},
				(one) => one.id,
				this.#wanted,
				{ from }
			);
			if (ask !== this.#asked) return;
			const rows = replace ? page.items : [...this.messages, ...page.items];
			// Folded back since it was asked for: no more than the panel is open to.
			this.messages = rows.slice(0, this.#wanted);
			this.total = page.total;
			this.unread = page.unread;
			this.state = 'read';
		} catch (error) {
			if (replace && ask === this.#asked) [this.state, this.failure] = ['failed', error];
		}
	}

	/** A row pressed: read at once here, then on the server, which rings every other tab. */
	async press(message: Message): Promise<void> {
		if (message.read) return;
		this.#mark(message.id);
		try {
			await api.post(`/messages/${message.id}/read`);
		} catch {
			await this.again();
		}
	}

	async remove(message: Message): Promise<void> {
		const at = this.messages.findIndex((one) => one.id === message.id);
		if (at === -1) return;
		this.messages = this.messages.filter((one) => one.id !== message.id);
		this.total = Math.max(0, this.total - 1);
		if (!message.read) this.unread = Math.max(0, this.unread - 1);
		try {
			await api.del(`/messages/${message.id}`);
		} catch {
			await this.again();
		}
	}

	async answer(message: Message, action: string): Promise<void> {
		this.#mark(message.id);
		/* A declined request is named as it stood when it was pressed. */
		const declined = action === 'decline' ? await requestNow(requestOf(message)) : null;
		try {
			await api.post(`/messages/${message.id}/answers/${action}`);
			if (declined) saidDeclined(declined);
		} catch (error) {
			/* A refusal the person can act on is said; the row comes back as it stands. */
			const words = error instanceof ApiError ? error.detail : undefined;
			toasts.show(words ?? MESSAGES.notAnswered, { tone: 'error', failure: error });
		} finally {
			await this.again();
		}
	}

	async readAll(): Promise<void> {
		this.messages = this.messages.map((one) => ({ ...one, read: true }));
		this.unread = 0;
		try {
			await api.post('/messages/read');
		} catch {
			await this.again();
		}
	}

	#mark(id: string): void {
		const was = this.messages.find((one) => one.id === id);
		if (!was || was.read) return;
		this.messages = this.messages.map((one) => (one.id === id ? { ...one, read: true } : one));
		this.unread = Math.max(0, this.unread - 1);
	}
}

/** One per tab, followed from the envelope on the top bar. */
export const inbox = new Inbox();
