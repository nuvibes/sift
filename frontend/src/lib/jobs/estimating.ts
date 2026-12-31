/*
 * What Time left says while a task has no time yet: Estimating, and what it waits for where the
 * server says (`NoEnd` in `kernel/jobs/task_state.py`). Never a clock: when a rate is quoted is the
 * work's, and a clock that ran out with no figure after it was a promise the work did not keep.
 */

/** Some of the run's files have finished, and no rate is quoted. */
export const ESTIMATING = 'Estimating';

/** What each pass has left is still being counted. */
export const COUNTING_THE_LIBRARY = 'Estimating: counting the files in your library';

/** Nothing has finished yet. */
export const ESTIMATING_FIRST_FILES = 'Estimating: waiting for the first files to finish';
