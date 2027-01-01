<script lang="ts">
	/* NOT ON THE GALLERY: it reads one person's held faces from the server and draws nothing without them; the row it draws is the person page's own "needs your input" row shape. */
	import Button from '$lib/components/common/Button.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import { addHeldFaces, heldFaces, type HeldFaces } from '$lib/components/swap/swap';
	import { fromWords } from './held-from';
	import { primedOr, readingAbout } from '$lib/entity/subject.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { pieceOf, thing } from '$lib/components/common/toast-pieces';

	interface Props {
		personId: string;
		name: string;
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
	const whence = $derived(fromWords(held.value.devices ?? []));
	const first = $derived(name.trim().split(/\s+/)[0] || 'this Person');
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
			toasts.show("Sift couldn't add the facial fingerprints. Try again in a moment.", {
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
				aria-label="Add {said} from a Swap"
				onclick={() => void add()}
			>
				Add
			</Button>
		</div>
		<p class="help">
			Someone sent you {first}'s facial fingerprints in a Swap. Add them so Sift can recognize {first}.
		</p>
	</div>
{/if}

<style>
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
