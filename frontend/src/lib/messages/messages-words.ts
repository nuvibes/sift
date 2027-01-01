// SPDX-License-Identifier: AGPL-3.0-or-later

import type { IconName } from '$lib/design/icons';
import { counted } from '$lib/entity/entity-counts';

export const MESSAGES = {
	title: 'Messages',
	envelope: (unread: number) => (unread === 0 ? 'Messages' : `Messages, ${counted(unread)} unread`),
	readAll: 'Mark all as read',
	remove: 'Remove message',
	unread: 'Unread',
	showEach: 'Show each',
	none: 'No messages.',
	failed: "Sift couldn't load your messages.",
	again: 'Try again',
	notAnswered: "Sift couldn't answer that message. Try again.",
	noun: 'messages'
} as const;

export function badgeOf(unread: number): string {
	return unread > 99 ? '99+' : String(unread);
}

const ICONS: Record<string, IconName> = {
	shared: 'group',
	added: 'add',
	invite_used: 'supervised_user_circle',
	outside_sign_in: 'language',
	swap_asked: 'swap_horiz',
	swap_approved: 'swap_horiz',
	swap_declined: 'swap_horiz',
	swap_waiting: 'swap_horiz'
};

export function iconOfKind(kind: string): IconName {
	return ICONS[kind] ?? 'mail';
}
