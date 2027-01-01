import type { IconName } from '$lib/design/icons';
import type { components } from '$lib/api/schema';

export const CLICK_THROUGH = 'Press for more details.';

const thisOne = (what?: string) => (what ? `this ${what}` : 'this item');
const sharedWords = (what?: string) => `guests you chose can see ${thisOne(what)}`;
const restrictedWords = (what?: string) => `guests you chose can never see ${thisOne(what)}`;
const BOTH_WORDS = 'shared with some guests and restricted from others';

const SHARED_NAME = 'Shared with guests you chose';
const RESTRICTED_NAME = 'Restricted from guests you chose';
const BOTH_NAME = 'Shared with some guests and restricted from others';

const theOne = (what?: string) => (what ? `the ${what}` : 'the item');
const setHere = (what?: string) => `set on ${theOne(what)} itself`;
const setAbove = (what?: string) => `set on something that contains ${theOne(what)}`;

const guestsOff = (what?: string) =>
	`everyone you shared ${thisOne(what)} with has sign-in turned off`;
const guestsOffSentence = (what?: string) =>
	`Everyone you shared ${thisOne(what)} with has sign-in turned off. They can't see it until you turn it on in User Management.`;

export const HIDDEN_VERB = 'Hidden';
export const HIDDEN_REST = 'only visible to you after you unlock Hidden with your PIN';
export const HIDDEN_WORDS = `${HIDDEN_VERB}: ${HIDDEN_REST}`;
export const HIDDEN_REACH =
	'Hidden files are only hidden from you. Other users can still see what you share with them.';

export const HIDDEN_EXPLAINS = 'Only visible to you after you unlock Hidden with your PIN.';

export const HIDDEN_HINT = `${HIDDEN_EXPLAINS} ${CLICK_THROUGH}`;

export const ONE_GUEST_EACH =
	"Create a separate guest for each person. People who share a guest account can see and control each other's players.";

type MarkKind = 'shared' | 'restricted' | 'both';

export interface Mark {
	kind: MarkKind;
	icon: IconName;
	here: boolean;
	filled: boolean;
	verb: string;
	rest: string;
	words: string;
	sentence: string;
}

type MarkFacts = Partial<
	Pick<
		components['schemas']['AssetSummary'],
		'shared' | 'restricted' | 'shared_here' | 'restricted_here' | 'guests_off'
	>
>;

export function markFor(
	facts: MarkFacts,
	{ file = false, what = file ? 'file' : undefined }: { file?: boolean; what?: string } = {}
): Mark | null {
	const shared = facts.shared === true;
	const restricted = facts.restricted === true;
	if (!shared && !restricted) return null;

	const sharedHere = facts.shared_here === true;
	const restrictedHere = facts.restricted_here === true;
	const decidedHere =
		shared && restricted ? sharedHere || restrictedHere : restricted ? restrictedHere : sharedHere;
	const saysWhere = file || facts.shared_here !== undefined || facts.restricted_here !== undefined;
	const here = saysWhere ? decidedHere : true;
	const filled = here;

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
