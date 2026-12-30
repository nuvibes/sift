<script lang="ts">
	/* NOT ON THE GALLERY: the one line a wall's header says while files arrive. */
	import Icon from '$lib/components/Icon.svelte';
	import { AssetLink, SettingLink, Spinner, Tooltip } from '$lib/components/common';
	import { filesSaid } from '$lib/entity/entity-counts';
	import { importTime } from '$lib/jobs/import-time';
	import { imports } from '$lib/library/imports.svelte';

	/* How many and how long, off the page of tasks already held. Past that page's end the count is
	   the least there are. */
	function hint(): string {
		const files = `Importing ${imports.arrivingWhole ? '' : 'at least '}${filesSaid(imports.arriving)}`;
		const time = importTime(imports.page);
		return time === null ? files : `${files}. ${time}.`;
	}
</script>

{#if imports.arriving > 0}
	<span class="working" role="status">
		<Tooltip label={hint()} placement="bottom" shrinks>
			<span class="line">
				<span class="turning"><Spinner size={10} /></span>
				<Icon name="upload" size={16} />
				<!-- A figure only where the queue's first page held every task still to do. -->
				<span class="what">
					Importing
					{#if imports.arrivingWhole && imports.arriving === 1 && imports.arrivingFile}
						<AssetLink id={imports.arrivingFile.id}>{imports.arrivingFile.name}</AssetLink>
					{:else}
						<SettingLink section="jobs">
							{imports.arrivingWhole ? filesSaid(imports.arriving) : 'files'}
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
