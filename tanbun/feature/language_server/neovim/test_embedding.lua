-- Headless integration: real Neovim UI mappings + real stdio Tanbun LSP.
local api = vim.api
local review = dofile(vim.env.TANBUN_REVIEW_MODULE)
review.setup()
local notices = {}
vim.notify = function(message) notices[#notices + 1] = message end
local original = {
  '# title', '  記憶: 説明', '  長期記憶: 説明', '  心: 一', '  心: 二',
  '  😀記憶から長期記憶へ', '  記憶を保つ', '  心',
}
local path = vim.env.TANBUN_REVIEW_TEST_DIR .. '/review.tb'
vim.fn.writefile(original, path)
vim.cmd.edit(vim.fn.fnameescape(path))
local source = api.nvim_get_current_buf()
vim.bo[source].filetype = 'tanbun'
local client_id = vim.lsp.start({
  name = 'tanbun',
  cmd = { vim.env.TANBUN_TEST_PYTHON, '-c',
    'from tanbun.feature.language_server.server import language_server; language_server.start_io()' },
  root_dir = vim.env.TANBUN_REVIEW_TEST_DIR,
  capabilities = review.capabilities(),
})
local function wait(condition, message)
  assert(vim.wait(10000, condition, 10), message)
end
wait(function()
  local client = vim.lsp.get_client_by_id(client_id)
  return client and client.initialized and vim.lsp.buf_is_attached(source, client_id)
end, 'LSP did not initialize')

local menu
vim.lsp.get_client_by_id(client_id):request('textDocument/codeAction', {
  textDocument = { uri = vim.uri_from_bufnr(source) },
  range = { start = { line = 0, character = 0 }, ['end'] = { line = 0, character = 0 } },
  context = { diagnostics = {} },
}, function(err, result)
  assert(not err, vim.inspect(err))
  menu = result
end, source)
wait(function() return menu ~= nil end, 'no code action response')
assert(#menu == 1 and menu[1].command.command == 'tanbun.previewEmbeddings', 'missing review action')

local function open(from_action)
  api.nvim_set_current_buf(source)
  if from_action then
    vim.lsp.commands[menu[1].command.command](menu[1].command, { bufnr = source, client_id = client_id })
  else
    vim.cmd.TanbunEmbeddingReview()
  end
  wait(function() return vim.bo.filetype == 'tanbun-embedding-review' end, 'no review buffer')
  return api.nvim_get_current_buf()
end
local function key(value)
  api.nvim_feedkeys(api.nvim_replace_termcodes(value, true, false, true), 'xt', false)
end
local function line(index)
  return api.nvim_buf_get_lines(0, index - 1, index, false)[1]
end
local function contents()
  return api.nvim_buf_get_lines(source, 0, -1, false)
end

local preview = open(true)
assert(line(1):find('選択 3 / 4', 1, true))
assert(line(4):find('長期{記憶}: 説明', 1, true), 'definition name not offered')
assert(line(5):find('{長期記憶}', 1, true))
assert(line(7):find('[!]', 1, true))
api.nvim_win_set_cursor(0, { 7, 0 })
key('<Space>')
assert(line(7):find('[!]', 1, true), 'blocked row was selectable')
api.nvim_win_set_cursor(0, { 5, 0 })
key('<Space>')
assert(line(5):find('[ ]', 1, true))
key('<CR>')
assert(api.nvim_get_current_buf() == source)
assert(not api.nvim_buf_is_valid(preview), 'scratch preview was not cleaned up')
assert(contents()[3] == '  長期{記憶}: 説明', 'definition name edit not applied')
assert(contents()[6] == original[6], 'deselected row changed')
assert(contents()[7] == '  {記憶}を保つ', 'selected row not applied')
assert(contents()[8] == original[8], 'blocked row changed')
assert(vim.deep_equal(vim.fn.readfile(path), original), 'file was saved implicitly')
vim.cmd.undo()
assert(vim.deep_equal(contents(), original), 'one undo did not restore source')

open()
key('<CR>')
assert(contents()[6] == '  😀{記憶}から{長期記憶}へ', 'UTF-16/multiple edits failed')
assert(contents()[7] == '  {記憶}を保つ')
vim.cmd.undo()
assert(vim.deep_equal(contents(), original), 'multiple row edits did not undo together')

preview = open()
key('n')
assert(line(1):find('選択 0 / 4', 1, true))
key('<CR>')
assert(api.nvim_get_current_buf() == preview, 'empty selection applied')
key('a')
assert(line(1):find('選択 3 / 4', 1, true))
key('q')
assert(vim.deep_equal(contents(), original), 'cancel modified source')

preview = open()
vim.bo[source].readonly = true
key('<CR>')
assert(api.nvim_get_current_buf() == preview, 'readonly buffer edited')
vim.bo[source].readonly = false
assert(vim.deep_equal(contents(), original))
key('<Esc>')

preview = open()
api.nvim_buf_set_lines(source, 5, 6, false, { '  取得後に変更した行' })
key('<CR>')
assert(api.nvim_get_current_buf() == preview, 'stale preview applied')
assert(contents()[6] == '  取得後に変更した行')
assert(contents()[7] == original[7], 'stale preview partially applied')
assert(notices[#notices]:find('開き直して', 1, true))
key('q')
vim.lsp.stop_client(client_id, true)
print('Neovim embedding review passed')
vim.cmd('qa!')
