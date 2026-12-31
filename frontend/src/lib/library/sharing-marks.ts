/* What the badge in the corner of a thing means, and the words for it. */

import type { IconName } from '$lib/design/icons';
import type { components } from '$lib/api/schema';

/** What a mark's tooltip ends with, because a mark that can be pressed says so. */
export const CLICK_THROUGH = 'Press for more details.';

/* What each answer means, as the tooltip's sentence after the status word. */
const thisOne = (what?: string) => (what ? `this ${what}` : 'this item');
const sharedWords = (what?: string) => `guests you chose can see ${thisOne(what)}`;
const restrictedWords = (what?: string) => `guests you chose can never see ${thisOne(what)}`;
const BOTH_WORDS = 'shared with some guests and restricted from others';

/* The same answers as a name a screen reader says, which starts with the answer itself. */
const SHARED_NAME = 'Shared with guests you chose';
const RESTRICTED_NAME = 'Restricted from guests you chose';
const BOTH_NAME = 'Shared with some guests and restricted from others';

/* Where the switch is, in the words a person uses for it. */
const theOne = (what?: string) => (what ? `the ${what}` : 'the item');
const setHere = (what?: string) => `set on ${theOne(what)} itself`;
const setAbove = (what?: string) => `set on something that contains ${theOne(what)}`;

/* Added while nobody it is shared with can sign in, so nobody sees it for now. */
const guestsOff = (what?: string) =>
	`everyone you shared ${thisOne(what)} with has sign-in turned off`;
const guestsOffSentence = (what?: string) =>
	`Everyone you shared ${thisOne(what)} with has sign-in turned off. They can't see it until you turn it on in User Management.`;

/* Hidden, split the way the other three are. */
export const HIDDEN_VERB = 'Hidden';
export const HIDDEN_REST = 'only visible to you after you unlock Hidden with your PIN';
export const HIDDEN_WORDS = `${HIDDEN_VERB}: ${HIDDEN_REST}`;
/** What hiding reaches, said wherever Hidden is explained. */
export const HIDDEN_REACH =
	'Hidden files are only hidden from you. Other users can still see what you share with them.';

/** The same fact as a sentence that stands on its own. */
export const HIDDEN_EXPLAINS = 'Only visible to you after you unlock Hidden with your PIN.';

/** Hidden as a Hint's sentence on a mark that can be pressed. */
export const HIDDEN_HINT = `${HIDDEN_EXPLAINS} ${CLICK_THROUGH}`;

/** Said where a guest is created and where one is shared with: one sign-in is one audience. */
export const ONE_GUEST_EACH =
	"Create a separate guest for each person. People who share a guest account can see and control each other's players.";

type MarkKind = 'shared' | 'restricted' | 'both';

export interface Mark {
	kind: MarkKind;
	icon: IconName;
	/** Whether the decision was made on this thing itself. */
	here: boolean;
	/** How to draw it: solid where the switch is on this thing, hollow where it is above it. */
	filled: boolean;
	/** The status word, which carries its own colour wherever it is drawn. */
	verb: string;
	/** The rest of the tooltip's sentence, in ordinary ink, ending with what a press does. */
	rest: string;
	/** The mark as one plain sentence, for an accessible name, which cannot be two elements. */
	words: string;
	/** The Hint's words under the status word, ending with what a press does. */
	sentence: string;
}

type MarkFacts = Partial<
	Pick<
		components['schemas']['AssetSummary'],
		'shared' | 'restricted' | 'shared_here' | 'restricted_here' | 'guests_off'
	>
>;

/** The mark for one thing, or null when nothing has been said about it, which is most of a
 * library. */
export function markFor(
	facts: MarkFacts,
	{ file = false, what = file ? 'file' : undefined }: { file?: boolean; what?: string } = {}
): Mark | null {
	const shared = facts.shared === true;
	const restricted = facts.restricted === true;
	if (!shared && !restricted) return null;

	// WHERE THE SWITCH IS, read from the facts wherever they say.
	const sharedHere = facts.shared_here === true;
	const restrictedHere = facts.restricted_here === true;
	const decidedHere =
		shared && restricted ? sharedHere || restrictedHere : restricted ? restrictedHere : sharedHere;
	const saysWhere = file || facts.shared_here !== undefined || facts.restricted_here !== undefined;
	const here = saysWhere ? decidedHere : true;
	const filled = here;

	// Where the switch is, said in words as well as drawn, because a filled-versus-hollow glyph is
	// only legible to somebody who already knows the rule.
	const switchedAt = here ? setHere(what) : setAbove(what);
	const off = shared && facts.guests_off === true;
	const ending = off ? `${guestsOffSentence(what)} ${CLICK_THROUGH}` : CLICK_THROUGH;

	const built = (
		kind: MarkKind,
		icon: IconName,
		verb: string,
		said: string,
		name: string
	): Mark => ({
		kind,
		icon,
		here,
		filled,
		verb,
		// Drawn after the status word and a colon.
		rest: `${said}, ${switchedAt}. ${ending}`,
		words: off ? `${name}, ${switchedAt}, but ${guestsOff(what)}` : `${name}, ${switchedAt}`,
		sentence: `${said.charAt(0).toUpperCase()}${said.slice(1)}, ${switchedAt}. ${ending}`
	});

	if (shared && restricted)
		return built('both', 'group', 'Shared and restricted', BOTH_WORDS, BOTH_NAME);
	if (restricted)
		return built('restricted', 'group_off', 'Restricted', restrictedWords(what), RESTRICTED_NAME);
	return built('shared', 'group', 'Shared', sharedWords(what), SHARED_NAME);
}
