// SPDX-License-Identifier: AGPL-3.0-or-later

const BOUNDARY = /(?<=[.!?])\s+(?=[A-Z0-9"'])/;

interface SplitHelp {
	help: string;
	more: string | null;
}

export function splitHelp(text: string, keep = 2): SplitHelp {
	const sentences = text.trim().split(BOUNDARY);
	if (sentences.length <= keep) return { help: text.trim(), more: null };
	return {
		help: sentences.slice(0, keep).join(' '),
		more: sentences.slice(keep).join(' ')
	};
}
