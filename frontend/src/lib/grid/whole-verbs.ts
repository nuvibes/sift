// SPDX-License-Identifier: AGPL-3.0-or-later
/* Which verbs take everything a wall matches, and the most files each of the others takes. */

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { Verb, VerbPick } from '$lib/components/common/verbs';
import { filesSaid } from '$lib/entity/entity-counts';
import type { Everything } from '$lib/library/kept-selection.svelte';
import { MOST_SELECTED } from './grid.svelte';

/** The files one press of Compress or Run task names: the server's own most. */
const MOST_A_PRESS = 500;

/** Every file, or no more than so many, with what pressing it is `to` do. */
type Takes = 'everything' | { most: number; to: string };

const upTo = (to: string, most: number = MOST_SELECTED): Takes => ({ most, to });

/** Every verb a selection of files is offered (`fileVerbs`), by its id. A verb on one file alone
 * (`singleOnly`) is about the file it was opened on, so it is not here. */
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
	play: upTo('play them'),
	theater: upTo('open them in Theater'),
	assign: upTo('add them to a person'),
	site: upTo('add them to a Site'),
	save: upTo('save them to this device'),
	rename: upTo('rename them'),
	compress: upTo('compress them', MOST_A_PRESS),
	'auto-enrich': upTo('auto-enrich them'),
	enrich: upTo('enrich them'),
	'keep-local': upTo('keep them from being enriched'),
	'keep-from-swaps': upTo('keep them out of swaps'),
	'run-now': upTo('run a task on them', MOST_A_PRESS),
	share: upTo('share them'),
	ask: upTo('ask for them in a swap'),
	hide: upTo('hide or unhide them')
};

/** A verb with no line above is held to the most a selection by id can be. */
const ANY_OTHER = upTo('do this');

const LISTING = 'Sift is still listing these files. Wait for it to finish.';

function greyed(verb: Verb, why: string): Verb {
	return {
		...verb,
		children: undefined,
		pick: undefined,
		stars: undefined,
		// A door that opens onto nothing is a press of its own, and says why.
		leads: undefined,
		// A finger reads the reason on a row behind the dots: a press on the bar says it on hover.
		primary: verb.primary && !phoneWidth.yes,
		disabled: true,
		why
	};
}

/** The files by id, or null where they could not be read, which is said. */
type ById = () => Promise<string[] | null>;

/* A verb that takes files by id, under its limit: they are read at the press. */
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

/** These verbs over everything: whole where they take it, greyed with the reason where it is more
 * than they take, and all of them while its files are still being listed. */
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
