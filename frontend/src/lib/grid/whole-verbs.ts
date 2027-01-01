// SPDX-License-Identifier: AGPL-3.0-or-later

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { Verb, VerbPick } from '$lib/components/common/verbs';
import { filesSaid } from '$lib/entity/entity-counts';
import type { Everything } from '$lib/library/kept-selection.svelte';
import { MOST_SELECTED } from './grid.svelte';

type Takes = 'everything' | { most: number; to: string };

const upTo = (to: string): Takes => ({ most: MOST_SELECTED, to });

export const TAKES: Readonly<Record<string, Takes>> = {
	add: 'everything',
	tag: 'everything',
	collect: 'everything',
	photo_set: 'everything',
	song: 'everything',
	favorite: 'everything',
	pin: 'everything',
	rate: 'everything',
	move: 'everything',
	delete: 'everything',
	hide: 'everything',
	unhide: 'everything',
	play: upTo('play them'),
	theater: upTo('open them in Theater'),
	assign: upTo('add them to a Person'),
	site: upTo('add them to a Site'),
	save: upTo('save them to this device'),
	rename: upTo('rename them'),
	compress: upTo('compress them'),
	'auto-enrich': upTo('auto-enrich them'),
	enrich: upTo('enrich them'),
	'keep-local': upTo('turn off lookups for them'),
	'keep-from-swaps': upTo('keep them out of Swaps'),
	'run-now': upTo('run a task on them'),
	share: upTo('share them'),
	ask: upTo('ask for them in a Swap')
};

const ANY_OTHER = upTo('do this');

const LISTING = 'Sift is still loading these files. Wait for it to finish.';

function greyed(verb: Verb, why: string): Verb {
	return {
		...verb,
		children: undefined,
		pick: undefined,
		stars: undefined,
		leads: undefined,
		primary: verb.primary && !phoneWidth.yes,
		disabled: true,
		why
	};
}

type ById = () => Promise<string[] | null>;

function readFirst(verb: Verb, byId: ById): Verb {
	const { run, pick } = verb;
	return {
		...verb,
		...(run ? { run: () => void byId().then((ids) => ids && run(ids)) } : {}),
		...(pick ? { pick: pickReadFirst(pick, byId) } : {})
	};
}

function pickReadFirst(list: VerbPick, byId: ById): VerbPick {
	return {
		...list,
		already: undefined,
		unpick: undefined,
		pick: async (_ids, choice) => {
			const ids = await byId();
			return ids ? list.pick(ids, choice) : 'refused';
		}
	};
}

export function overEverything(
	verbs: readonly Verb[],
	whole: Everything,
	byId: ById,
	above: Takes = ANY_OTHER
): Verb[] {
	return verbs.map((verb) => {
		if (verb.singleOnly || verb.disabled) return verb;
		if (whole.kept.state !== 'ready') return greyed(verb, LISTING);
		const takes = TAKES[verb.id] ?? above;
		if (takes !== 'everything' && whole.count > takes.most)
			return greyed(verb, `Select ${filesSaid(takes.most)} or fewer to ${takes.to}.`);
		if (verb.children)
			return { ...verb, children: overEverything(verb.children, whole, byId, takes) };
		return takes === 'everything' ? verb : readFirst(verb, byId);
	});
}
