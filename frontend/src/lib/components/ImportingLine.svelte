<script lang="ts">
	/* NOT ON THE GALLERY: the one line a wall's header says while files arrive. */
	import { onDestroy } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { AssetLink, SettingLink, Spinner, Tooltip } from '$lib/components/common';
	import { filesSaid } from '$lib/entity/entity-counts';
	import { importTime } from '$lib/jobs/import-time';
	import { imports } from '$lib/library/imports.svelte';

	/* The time left is off the page of tasks, read only while somebody points at the line. */
	let tasks: ReturnType<typeof imports.drawsTasks> | null = null;
	let timed = $state(false);

	function pointed() {
		if (tasks !== null) return;
		const mine = (tasks = imports.drawsTasks());
		void mine.read.then(() => (timed = tasks === mine));
	}

	function left() {
		tasks?.done();
		tasks = null;
		timed = false;
	}

	onDestroy(left);

	function hint(): string {
		const files = `Importing ${filesSaid(imports.arriving)}`;
		const time = timed ? importTime(imports.tasks) : null;
		return time === null ? files : `${files}. ${time}.`;
	}
</script>

{#if imports.arriving > 0}
	<span
		class="working"
		role="status"
		onpointerenter={pointed}
		onpointerleave={left}
		onfocusin={pointed}
		onfocusout={left}
	>
		<Tooltip label={hint()} placement="bottom" shrinks>
			<span class="line">
				<span class="turning"><Spinner size={10} /></span>
				<Icon name="upload" size={16} />
				<span class="what">
					Importing
					{#if imports.arriving === 1 && imports.arrivingFile}
						<AssetLink id={imports.arrivingFile.id}>{imports.arrivingFile.name}</AssetLink>
					{:else}
						<SettingLink section="jobs">
							{filesSaid(imports.arriving)}
						</SettingLink>
					{/if}
				</span>
			</span>
		</Tooltip>
	</span>
{/if}

<style>
	.working {
		display: inline-flex;
		min-inline-size: 0;
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	.line {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	/* A long name wraps rather than widening the header. */
	.what {
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	/* The arc is drawn in the colour of what it sits in. */
	.turning {
		display: inline-flex;
		color: var(--sift-accent);
	}
</style>
