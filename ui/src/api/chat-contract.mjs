const INVALID_ANSWER_MESSAGE = '智能助手没有返回有效回答，请重新提问'


const normalizeText = (value) => {
  // 只有非空字符串可以作为回答或公开错误提示，避免显示 undefined。
  if (typeof value !== 'string') return ''
  return value.trim()
}


const normalizeHistory = (history) => {
  // 只保留模型允许接收的 user/assistant 历史，并限制最近 8 条，避免请求体无限增长。
  if (!Array.isArray(history)) return []
  return history
    .map((item) => ({
      role: item?.role,
      content: normalizeText(item?.content),
    }))
    .filter((item) => (item.role === 'user' || item.role === 'assistant') && item.content)
    .slice(-8)
}


export const buildChatRequest = (message, history = []) => {
  // 与 FastAPI ChatRequest 保持一致，旧字段 query 不再进入请求体。
  return {
    message: normalizeText(message),
    history: normalizeHistory(history),
  }
}


export const readChatAnswer = (response) => {
  // HTTP成功不代表业务结构一定正确，还需要检查 success 和 answer。
  const answer = normalizeText(response?.answer)
  if (response?.success !== true || !answer) {
    throw new Error(INVALID_ANSWER_MESSAGE)
  }
  return answer
}


export const getApiErrorMessage = (error) => {
  // 后端已经清理过的中文 message 优先级最高，其次兼容旧 detail 格式。
  const response = error?.response
  const publicMessage = normalizeText(response?.data?.message)
  if (publicMessage) return publicMessage

  const detail = normalizeText(response?.data?.detail)
  if (detail) return detail

  // 没有 response 说明请求未到达服务或网络连接已经中断。
  if (!response) {
    return '网络连接失败，请检查前后端服务'
  }

  if (response.status === 404) {
    return '请求的接口不存在'
  }
  if (response.status === 503) {
    return '智能助手服务暂时不可用，请稍后重试'
  }
  return '请求失败，请稍后重试'
}
