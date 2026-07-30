import axios from 'axios'
import { buildChatRequest, getApiErrorMessage } from './chat-contract.mjs'

// 创建 axios 基础实例，保留原有 /api 代理路径。
const api = axios.create({
  baseURL: '/api',
  headers: {
    'Content-Type': 'application/json',
    'Cache-Control': 'no-cache',
    Pragma: 'no-cache',
  },
})

// 每次请求前增加日志与请求头，便于联调与问题追踪。
api.interceptors.request.use(
  (config) => {
    if ((config.method || '').toLowerCase() === 'get') {
      config.params = {
        ...(config.params || {}),
        _t: Date.now(),
      }
    }
    console.log('API请求:', config.method?.toUpperCase(), config.url, config.data)
    return config
  },
  (error) => {
    console.error('请求配置异常:', error)
    return Promise.reject(error)
  },
)

// 统一返回体解包与错误文案标准化，避免出现 Python trace 的敏感细节。
api.interceptors.response.use(
  (response) => {
    console.log('API响应:', response.status, response.data)
    return response.data
  },
  (error) => {
    console.error('API错误:', error.response?.status, error.response?.data)
    throw new Error(getApiErrorMessage(error))
  },
)

const parseSseStreamPayload = async (response, onMessage) => {
  // SSE 协议逐行解析，支持 event + data 两类行，空行触发一次事件提交。
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let eventName = 'message'
  let dataLines = []

  const flushCurrentEvent = () => {
    if (!dataLines.length) {
      return
    }
    const rawData = dataLines.join('\n').trim()
    if (!rawData) {
      dataLines = []
      return
    }
    let payload = null
    try {
      payload = JSON.parse(rawData)
    } catch (error) {
      console.error('SSE data parse error', error, rawData)
      dataLines = []
      return
    }
    onMessage({
      event: eventName,
      payload,
    })
    dataLines = []
    eventName = 'message'
  }

  while (true) {
    const { value, done } = await reader.read()
    if (done) {
      flushCurrentEvent()
      break
    }

    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''

    for (const line of lines) {
      const rawLine = line.trim()
      if (!rawLine) {
        flushCurrentEvent()
        continue
      }
      if (rawLine.startsWith('event:')) {
        eventName = rawLine.slice(6).trim()
        continue
      }
      if (rawLine.startsWith('data:')) {
        dataLines.push(rawLine.slice(5).trim())
      }
    }
  }
}

// AI 对话 API
export const chatAPI = {
  // 一次性 JSON 调用：/chat，返回完整 answer。
  sendMessage: async (message, history = []) => {
    return await api.post('/chat', buildChatRequest(message, history))
  },

  // SSE 调用：/chat，返回事件流（start/chunk/done/error）。通过 Accept 头切换为流式。
  sendStreamMessage: async (message, history = [], onMessage, onError, onDone) => {
    const requestBody = buildChatRequest(message, history)
    let finalAnswer = ''
    try {
      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'text/event-stream',
        },
        body: JSON.stringify(requestBody),
      })

      if (!response.ok) {
        const err = new Error('请求失败')
        err.response = {
          status: response.status,
          data: await response.text(),
        }
        throw err
      }

      if (!response.body) {
        throw new Error('当前浏览器不支持 SSE 分片读取')
      }

      await parseSseStreamPayload(response, ({ event, payload }) => {
        if (event === 'chunk' && payload?.type === 'chunk') {
          const chunk = String(payload.content || '')
          finalAnswer += chunk
          if (onMessage) onMessage(chunk)
          return
        }

        if (event === 'done') {
          finalAnswer = typeof payload?.answer === 'string' ? payload.answer : finalAnswer
          if (onDone) onDone(finalAnswer)
        }

        if (event === 'error') {
          const message =
            String(payload?.message || payload?.error || '助手服务返回异常，请稍后再试')
          const error = new Error(message)
          error.response = {
            status: 503,
            data: payload,
          }
          if (onError) {
            onError(error)
          }
          throw error
        }
      })
      if (!finalAnswer.trim()) {
        throw new Error('助手未返回有效回答，请稍后重试')
      }

      return {
        success: true,
        answer: finalAnswer,
      }
    } catch (error) {
      if (onError) {
        onError(error)
      }
      throw new Error(getApiErrorMessage({ response: error.response }))
    }
  },
}

// 仅保留现有接口映射，不改动旧功能。
export const deliveryAPI = {
  checkRange: async (address, travel_mode = 3) => {
    return await api.post('/delivery', {
      address,
      travel_mode,
    })
  },
}

export const menuAPI = {
  getMenuList: async () => {
    return await api.get('/menu/list')
  },
}

export const faqAPI = {
  suggest: async (query) => {
    return await api.get('/faq/suggest', {
      params: { query },
    })
  },
}

export const reservationAPI = {
  list: async (limit = 20, status_filter = 'pending') => {
    // 右侧“预订信息”展示 Agent 提交的预约申请；status_filter 控制待审核、已通过、已拒绝或全部。
    return await api.get('/reservation/pending', {
      params: { limit, status_filter },
    })
  },
  approvePending: async (id, review_comment = '') => {
    // 管理员审核通过后，后端会生成正式预约并回写 pending 申请状态。
    return await api.post(`/reservation/pending/${id}/approve`, {
      review_comment,
    })
  },
  rejectPending: async (id, review_comment = '') => {
    // 管理员审核拒绝只更新 pending 申请状态，不会生成正式预约。
    return await api.post(`/reservation/pending/${id}/reject`, {
      review_comment,
    })
  },
}

export const healthAPI = {
  checkHealth: async () => {
    return await api.get('/health')
  },
}

export default api

