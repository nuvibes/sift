/*
 * The Notices: something new after an update, or why a thing is off. Each is offered by whatever
 * knows its fact, shown once per User for one occasion (a version, a change) and remembered on the
 * account. One is shown at a time; the others wait their turn in `NOTICE_ORDER`.
 */
import { untrack } from 'svelte';

import { markSeen, seenFor } from '$lib/shell/interface-state.svelte';
import type { NoticeTone } from '$lib/components/common/Notice.svelte';

type NoticeId =
	| 'notice.new_version'
	| 'notice.signing_off'
	| 'notice.swap_no_tunnel'
	| 'notice.cookies_waiting'
	| 'notice.models_changed'
	| 'notice.updated';

/** Which goes first when several apply: the shell's banners' order, what is off before what is new. */
const NOTICE_ORDER: readonly NoticeId[] = [
	'notice.new_version',
	'notice.signing_off',
	'notice.swap_no_tunnel',
	'notice.cookies_waiting',
	'notice.models_changed',
	'notice.updated'
];

interface NoticeOffer {
	id: NoticeId;
	/** What it is shown for: a version, a change; a new one is shown again. */
	occasion: string;
	badge: string;
	tone: NoticeTone;
	sentence: string;
	action: string;
	onaction: () => void;
	/** Anything else closing it settles, besides the account's mark. */
	onclose?: () => void;
	/** The `data-tip` of the control it points at, where it points at one on this screen. */
	at?: string;
}

class Notices {
	#offers = $state<NoticeOffer[]>([]);

	/** The one shown now: the first in order of those offered. */
	get showing(): NoticeOffer | null {
		const sorted = [...this.#offers].sort(
			(a, b) => NOTICE_ORDER.indexOf(a.id) - NOTICE_ORDER.indexOf(b.id)
		);
		return sorted[0] ?? null;
	}

	/** Offer one, unless this User has seen it for this occasion or the account's copy is unread. */
	async offer(one: NoticeOffer): Promise<void> {
		let seen: string | null;
		try {
			seen = await seenFor(one.id);
		} catch {
			return;
		}
		if (seen === one.occasion) return;
		this.#offers = [...this.#offers.filter((other) => other.id !== one.id), one];
	}

	/** Its fact went away before anybody closed it: not seen, so it may come back. */
	withdraw(id: NoticeId): void {
		/* Called from the effects that offer, which must not come to depend on the list. */
		const offers = untrack(() => this.#offers);
		if (offers.some((one) => one.id === id)) this.#offers = offers.filter((one) => one.id !== id);
	}

	/** Closed by Not now, Escape or the action: seen for good for this occasion. */
	close(id: NoticeId): void {
		const one = this.#offers.find((other) => other.id === id);
		if (!one) return;
		markSeen(id, one.occasion);
		one.onclose?.();
		this.withdraw(id);
	}

	press(id: NoticeId): void {
		const one = this.#offers.find((other) => other.id === id);
		if (!one) return;
		this.close(id);
		one.onaction();
	}
}

export const notices = new Notices();
