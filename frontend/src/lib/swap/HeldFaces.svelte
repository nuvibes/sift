<script lang="ts">
	/* NOT ON THE GALLERY: it reads one person's held faces from the server and draws nothing
	   without them; the row it draws is the person page's own "needs your input" row shape. */
	/*
	 * The face descriptions a swap brought for somebody this library already had, offered on their
	 * page.
	 *
	 * Another install's say-so about a person we know is a suggestion, never a reference trusted to
	 * name faces, so the swap holds them and nothing uses them until an admin presses Add here. The
	 * row has the shape of the one above it (`WaitingForYou`'s "need your input"): what is waiting
	 * on the left, the act on the right, one line under it saying what the press does.
	 *
	 * Draws nothing when nothing is waiting, which is the ordinary case, and for anybody but an
	 * admin: the routes are an admin's, like every swap route.
	 */
	import { Button, HistorySentence } from '$lib/components/common';
	import { addHeldFaces, heldFaces, type HeldFaces } from '$lib/components/swap/swap';
	import { fromWords } from './held-from';
	import { primedOr, readingAbout } from '$lib/entity/subject.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { pieceOf, thing } from '$lib/components/common/toast-pieces';

	interface Props {
		personId: string;
		/** Whose they are, said in the line under the row and in the toast. */
		name: string;
		/** Told how many were added, so what reads the references can read them again. */
		onadded?: (added: number) => void;
	}

	let { personId, name, onadded }: Props = $props();

	let asked = $state(0);
	let adding = $state(false);

	const NONE: HeldFaces = { waiting: 0, added: 0, devices: [] };
	const held = readingAbout<HeldFaces>(
		() => personId,
		async (id) => (session.isAdmin ? await primedOr('held', id, () => heldFaces(id)) : NONE),
		NONE,
		() => asked
	);

	const waiting = $derived(held.value.waiting);
	/* Which device they came from, by the name given it here: a few are named, the rest counted
	   and a press away, and faces from a swap History no longer has say what they always said. */
	const whence = $derived(fromWords(held.value.devices ?? []));
	const first = $derived(name.trim().split(/\s+/)[0] || 'this person');
	const said = $derived(
		waiting === 1 ? '1 facial fingerprint' : `${counted(waiting)} facial fingerprints`
	);

	async function add(): Promise<void> {
		adding = true;
		try {
			const answer = await addHeldFaces(personId);
			const added =
				answer.added === 1
					? '1 facial fingerprint'
					: `${counted(answer.added)} facial fingerprints`;
			toasts.show([`Added ${added} to `, thing('person', personId, name)]);
			onadded?.(answer.added);
		} catch (error) {
			toasts.show("The facial fingerprints couldn't be added. Try again in a moment.", {
				tone: 'error',
				failure: error
			});
		} finally {
			adding = false;
			asked += 1;
		}
	}
</script>

{#if waiting > 0}
	<div class="asks">
		<div class="row">
			<span class="number">{said} <HistorySentence pieces={whence.map(pieceOf)} /></span>
			<Button
				tone="secondary"
				icon="add"
				busy={adding}
				aria-label="Add {said} from a swap"
				onclick={() => void add()}
			>
				Add
			</Button>
		</div>
		<p class="help">
			Another person's Sift sent {first}'s facial fingerprints in a swap. Add the facial
			fingerprints so Sift can use them to recognize {first}.
		</p>
	</div>
{/if}

<style>
	/* The row, then the line saying what the press does, close under it: `WaitingForYou`'s shape. */
	.asks {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
	}

	.number {
		font: var(--text-body);
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink);
	}

	.help {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
