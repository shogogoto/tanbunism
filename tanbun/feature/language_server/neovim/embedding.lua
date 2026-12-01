-- Load once: local review = dofile('/path/to/embedding.lua'); review.setup()
local M = {}
local api = vim.api
local command = 'tanbun.previewEmbeddings'
local active
local generation = 0

local function warn(message)
  vim.notify(message, vim.log.levels.WARN, { title = 'Tanbun 埋め込み補完' })
end

local function close()
  if active and api.nvim_win_is_valid(active) then
    api.nvim_win_close(active, true)
  end
  active = nil
end

local function show(source, plan, client, tick)
  local rows = plan.rows
  if #rows == 0 then
    vim.notify('このファイルに埋め込み補完の候補はありません')
    return
  end
  close()
  local selected = {}
  for i, row in ipairs(rows) do
    selected[i] = #row.edits > 0
  end
  local buf = api.nvim_create_buf(false, true)
  vim.bo[buf].bufhidden = 'wipe'
  vim.bo[buf].filetype = 'tanbun-embedding-review'
  local width = math.max(1, math.min(110, vim.o.columns - 4))
  local height = math.max(1, math.min(#rows + 3, vim.o.lines - 6))
  local win = api.nvim_open_win(buf, true, {
    relative = 'editor', style = 'minimal', border = 'rounded',
    title = ' 用語の埋め込み補完 ', width = width, height = height,
    row = math.max(0, math.floor((vim.o.lines - height - 2) / 2)),
    col = math.max(0, math.floor((vim.o.columns - width - 2) / 2)),
  })
  active = win
  vim.wo[win].wrap = false
  vim.wo[win].cursorline = true

  local function render()
    local count = 0
    local lines = { '', 'Space: 切替  a: 全選択  n: 全解除  Enter: 適用  q/Esc: 中止', '' }
    for i, row in ipairs(rows) do
      local warning = type(row.warning) == 'string' and row.warning or nil
      local mark = warning and '!' or (selected[i] and 'x' or ' ')
      count = count + (selected[i] and 1 or 0)
      lines[#lines + 1] = string.format('[%s] %5d  %s%s', mark, row.line + 1,
        row.after, warning and (' — ' .. warning) or '')
    end
    lines[1] = string.format('選択 %d / %d 行（! は適用不可）', count, #rows)
    vim.bo[buf].modifiable = true
    api.nvim_buf_set_lines(buf, 0, -1, false, lines)
    vim.bo[buf].modifiable = false
  end

  local function apply()
    if not api.nvim_buf_is_valid(source) or not api.nvim_buf_is_loaded(source)
      or api.nvim_buf_get_changedtick(source) ~= tick
      or plan.uri ~= vim.uri_from_bufnr(source)
      or plan.version ~= vim.lsp.util.buf_versions[source] then
      warn('元のファイルが変更されました。一覧を開き直してください。')
      return
    end
    if not vim.bo[source].modifiable or vim.bo[source].readonly then
      warn('元のファイルは編集できません。')
      return
    end
    local edits = {}
    for i, row in ipairs(rows) do
      if selected[i] then
        local original = api.nvim_buf_get_lines(source, row.line, row.line + 1, false)[1]
        if original ~= row.before then
          warn('候補と元の行が一致しません。一覧を開き直してください。')
          return
        end
        vim.list_extend(edits, vim.deepcopy(row.edits))
      end
    end
    if #edits == 0 then
      vim.notify('適用する行が選択されていません')
      return
    end
    close()
    api.nvim_set_current_buf(source)
    -- 一度の操作でまとめて編集し、ファイルの保存は行わない。
    vim.lsp.util.apply_text_edits(edits, source, client.offset_encoding)
  end

  local function map(key, callback)
    vim.keymap.set('n', key, callback, { buffer = buf, silent = true, nowait = true })
  end
  map('<Space>', function()
    local index = api.nvim_win_get_cursor(win)[1] - 3
    if rows[index] and #rows[index].edits > 0 then
      selected[index] = not selected[index]
      render()
    end
  end)
  map('a', function()
    for i, row in ipairs(rows) do selected[i] = #row.edits > 0 end
    render()
  end)
  map('n', function()
    for i in ipairs(rows) do selected[i] = false end
    render()
  end)
  map('<CR>', apply)
  map('q', close)
  map('<Esc>', close)
  render()
  api.nvim_win_set_cursor(win, { 4, 0 })
end

function M.preview(bufnr, client_id)
  bufnr = bufnr or api.nvim_get_current_buf()
  local client
  for _, candidate in ipairs(vim.lsp.get_clients({ bufnr = bufnr })) do
    local provider = candidate.server_capabilities.executeCommandProvider
    if (not client_id or candidate.id == client_id) and provider
      and vim.tbl_contains(provider.commands or {}, command) then
      client = candidate
      break
    end
  end
  if not client then
    warn('対応するTanbun LSPに接続していません。LSPを更新・再起動してください。')
    return
  end
  generation = generation + 1
  local request_generation = generation
  local tick = api.nvim_buf_get_changedtick(bufnr)
  client:request('workspace/executeCommand', {
    command = command, arguments = { vim.uri_from_bufnr(bufnr) },
  }, function(err, result)
    vim.schedule(function()
      if request_generation ~= generation then return end
      if err then warn(err.message); return end
      if not api.nvim_buf_is_valid(bufnr) or api.nvim_buf_get_changedtick(bufnr) ~= tick
        or result.version ~= vim.lsp.util.buf_versions[bufnr] then
        warn('取得中に元のファイルが変更されました。一覧を開き直してください。')
        return
      end
      show(bufnr, result, client, tick)
    end)
  end, bufnr)
end

function M.capabilities()
  local capabilities = vim.lsp.protocol.make_client_capabilities()
  capabilities.experimental = { tanbunEmbeddingReview = true }
  return capabilities
end

function M.setup()
  vim.lsp.commands[command] = function(_, ctx)
    M.preview(ctx.bufnr, ctx.client_id)
  end
  api.nvim_create_user_command('TanbunEmbeddingReview', function() M.preview() end, { force = true })
end

return M
