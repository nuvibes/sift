<script lang="ts">
	import { goto } from '$app/navigation';
	import EntityCard from '$lib/components/entity/EntityCard.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import PickMenu from '$lib/components/common/PickMenu.svelte';
	import { usernames, type Username } from '$lib/people/usernames.svelte';
	import { askPeople, makePerson } from '$lib/people/people-picker';
	import { joinedTo } from '$lib/people/typed-person';
	import type { PickChoice } from '$lib/components/common/verbs';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		one: Username;
		detail: string;
		sites?: readonly { name: string; src: string }[];
		onjoined?: () => void;
	}

	let { one, detail, sites = [], onjoined }: Props = $props();

	let busy = $state(false);

	function shownAs(row: Username): string {
		return row.display_name || row.username;
	}

	function filesOf(row: Username): string {
		return `/browse?username=${encodeURIComponent(row.id)}`;
	}

	async function join(who: PickChoice) {
		if (busy) return;
		busy = true;
		try {
			const joined = await usernames.attach(one.id, joinedTo(who));
			toasts.show(
				[
					thing('username', one.id, shownAs(one)),
					' is ',
					joined.person_id
						? thing('person', joined.person_id, joined.person_name ?? '')
						: 'this Person'
				],
				{ tone: 'success' }
			);
			onjoined?.();
		} catch (error) {
			toasts.show("Sift couldn't assign that username", { tone: 'error', failure: error });
		} finally {
			busy = false;
		}
	}
</script>

<EntityCard href={filesOf(one)} name={shownAs(one)} creatorName={one.username} {sites} {detail}>
	{#snippet beneath()}
		<div class="ask">
			{#if one.number}
				<p class="number">ID {one.number}</p>
			{/if}
			<div class="answers">
				<Button tone="ghost" onclick={() => void goto(filesOf(one))}>Open the files</Button>
				<MenuButton
					label="Choose who {shownAs(one)} belongs to"
					disabled={momentary(busy)}
					scrolls={false}
				>
					{#snippet trigger({ props })}
						<Button {...props} tone="primary" {busy} type="button">Choose Person</Button>
					{/snippet}
					<PickMenu
						label="Add as Person"
						icon="person_add"
						kind="person"
						plural="People"
						inline
						ask={askPeople}
						onpick={(choice) => void join(choice)}
						oncreate={makePerson}
					/>
				</MenuButton>
			</div>
		</div>
	{/snippet}
</EntityCard>

<style>
	.ask {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-start: auto;
		padding-block-start: var(--space-1);
	}

	.number {
		margin: 0;
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink-3);
	}

	.answers {
		display: flex;
		flex-wrap: wrap;
		justify-content: flex-end;
		gap: var(--space-2);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.answers {
			flex-direction: column;
			align-items: stretch;
		}

		.answers :global(.btn) {
			inline-size: 100%;
			white-space: normal;
		}
	}
</style>
