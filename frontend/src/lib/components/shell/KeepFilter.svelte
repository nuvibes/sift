<script lang="ts">
	import type { Snippet } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import { saveProblem } from '$lib/entity/records.svelte';
	import { savedSearches } from '$lib/search/saved-searches.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import type { Subject } from './facet-labels';
	import { stage } from './stage.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		open: boolean;
		query: string;
		subject: Subject;
		chips: Snippet;
	}

	let { open = $bindable(), query, subject, chips }: Props = $props();

	let name = $state('');
	let keeping = $state(false);

	async function keep(event: Event) {
		event.preventDefault();
		const called = name.trim();
		if (!called || keeping) return;
		keeping = true;
		try {
			await savedSearches.save(called, query, subject);
			toasts.show(`Saved as "${called}" in the Filter panel`);
			open = false;
			name = '';
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't save that filter. Try again."), {
				tone: 'error',
				failure: error
			});
		} finally {
			keeping = false;
		}
	}
</script>

<Modal
	bind:open
	portalTo={stage.whatFillsTheWindow}
	title="Add to saved filters"
	description="Save these filters with a name, so you can apply them again from the Filter panel."
>
	<form id="keep-filter" class="keeping" onsubmit={keep}>
		<Field label="Name">
			{#snippet control({ id: fieldId, describedBy })}
				<!-- svelte-ignore a11y_autofocus: the sheet exists to be typed into -->
				<TextInput
					id={fieldId}
					bind:value={name}
					{describedBy}
					maxlength={120}
					placeholder="Beach videos"
					autocomplete="off"
					autofocus
				/>
			{/snippet}
		</Field>
		<div class="kept-chips" role="group" aria-label="The filters to save">
			{@render chips()}
		</div>
	</form>
	{#snippet footer()}
		<div class="decide">
			<Button type="button" onclick={() => (open = false)} disabled={momentary(keeping)}>
				Cancel
			</Button>
			<Hint onlyWhy heading="Save" sentence={name.trim() ? '' : GREYED.noName}>
				<Button
					type="submit"
					form="keep-filter"
					tone="primary"
					icon="save"
					busy={keeping}
					disabled={!name.trim()}
				>
					Save
				</Button>
			</Hint>
		</div>
	{/snippet}
</Modal>

<style>
	.keeping {
		display: grid;
		gap: var(--space-4);
	}

	.kept-chips {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
	}

	.decide {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
	}
</style>
