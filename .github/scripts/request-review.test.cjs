const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');

const workflow = fs.readFileSync('.github/workflows/request-review.yml', 'utf8');
const script = workflow.split('          script: |\n')[1].replace(/^            /gm, '');
const run = new (Object.getPrototypeOf(async function () {}).constructor)('github', 'context', 'core', 'process', script);

test('requests the configured maintainer for fork PRs, skips self, and fails when unset', async () => {
  for (const [maintainer, author, expected] of [['other-owner', 'contributor', 'other-owner'], ['Other-Owner', 'other-owner', null], ['', 'contributor', 'failed']]) {
    const calls = [];
    await run({ rest: { pulls: { requestReviewers: async (params) => calls.push(params.reviewers[0]) } } },
      { repo: { owner: 'owner', repo: 'repo' }, issue: { number: 1 }, payload: { pull_request: { user: { login: author }, head: { repo: { fork: true } } } } },
      { setFailed: () => calls.push('failed') }, { env: { REVIEW_MAINTAINER: maintainer } });
    assert.deepEqual(calls, expected ? [expected] : []);
  }
});
