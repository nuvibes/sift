import { untrack } from 'svelte';

import { markSeen, seenFor } from '$lib/shell/interface-state.svelte';
import type { NoticeTone } from '$lib/components/common/Notice.svelte';

type NoticeId =
	| 'notice.new_version'
	| 'notice.signing_off'
	| 'notice.cookies_waiting'
	| 'notice.models_changed'
	| 'notice.updated';

const NOTICE_ORDER: readonly NoticeId[] = [
	'notice.new_version',
	'notice.signing_off',
	'notice.cookies_waiting',
	'notice.models_changed',
	'notice.updated'
];

interface NoticeOffer {
	id: NoticeId;
	occasion: string;
	badge: string;
	tone: NoticeTone;
	sentence: string;
	action: string;
	onaction: () => void;
	onclose?: () => void;
	at?: string;
}

class Notices {
	#offers = $state<NoticeOffer[]>([]);

	get showing(): NoticeOffer | null {
		const sorted = [...this.#offers].sort(
			(a, b) => NOTICE_ORDER.indexOf(a.id) - NOTICE_ORDER.indexOf(b.id)
		);
		return sorted[0] ?? null;
	}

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

	withdraw(id: NoticeId): void {
		const offers = untrack(() => this.#offers);
		if (offers.some((one) => one.id === id)) this.#offers = offers.filter((one) => one.id !== id);
	}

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
