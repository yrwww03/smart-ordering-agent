"""FAQ 静态问答数据源，作为检索服务与 Milvus bootstrap 脚本的统一输入。"""

from api.schemas.faq import FaqSuggestion


FAQ_ITEMS: list[FaqSuggestion] = [
    # 餐厅基础信息：用于回答营业时间、地址、电话等确定性问题。
    FaqSuggestion(
        id=1,
        question="你们几点营业？",
        answer="本店周日至周四 10:00-21:00，周五周六 10:00-23:00。",
    ),
    FaqSuggestion(
        id=2,
        question="兰庭玉树太仓餐厅地址？",
        answer="餐厅地址是：北京市东城区东四十二条3号。",
    ),
    FaqSuggestion(
        id=3,
        question="餐厅电话是多少？",
        answer="大堂电话是 010-87621252。",
    ),
    FaqSuggestion(
        id=4,
        question="周末几点关门？",
        answer="周五和周六营业到 23:00，周日营业到 21:00。",
    ),
    FaqSuggestion(
        id=5,
        question="餐厅叫什么名字？",
        answer="餐厅名称是兰庭玉树太仓餐厅。",
    ),
    FaqSuggestion(
        id=6,
        question="可以咨询餐厅基础信息吗？",
        answer="可以，我可以回答餐厅地址、电话、营业时间等基础信息。",
    ),
    FaqSuggestion(
        id=7,
        question="到店前可以先电话咨询吗？",
        answer="可以，您可以拨打大堂电话 010-87621252 咨询。",
    ),
    # 菜单推荐相关：用于引导用户按价格、食材、做法、辣度等维度提问。
    FaqSuggestion(
        id=8,
        question="有推荐的素菜吗？",
        answer="有的，可以优先推荐清淡、清炒类不辣素菜。",
    ),
    FaqSuggestion(
        id=9,
        question="有不辣或微辣的推荐吗？",
        answer="可以，系统支持按不辣、微辣来筛选菜品。",
    ),
    FaqSuggestion(
        id=10,
        question="你们会提示过敏原吗？",
        answer="会的，菜品说明里会显示可能过敏原，方便您避开不适食材。",
    ),
    FaqSuggestion(
        id=11,
        question="可以按价格推荐菜吗？",
        answer="可以，您可以说出预算，例如 30 元以内，我会按价格筛选可供应菜品。",
    ),
    FaqSuggestion(
        id=12,
        question="可以按食材推荐吗？",
        answer="可以，您可以说明想吃牛肉、鸡肉、蔬菜等食材，我会按食材匹配菜品。",
    ),
    FaqSuggestion(
        id=13,
        question="可以按做法推荐菜吗？",
        answer="可以，您可以说清炒、爆炒、炖、蒸等做法，我会按烹饪方式筛选。",
    ),
    FaqSuggestion(
        id=14,
        question="能推荐特色菜吗？",
        answer="可以，系统支持优先查询餐厅特色菜。",
    ),
    FaqSuggestion(
        id=15,
        question="辣度数字是什么意思？",
        answer="辣度 0 表示不辣，1 表示微辣，2 表示中辣，3 表示重辣。",
    ),
    # 预约相关：用于解释预约需要收集哪些信息，以及确认流程。
    FaqSuggestion(
        id=16,
        question="可以预约吗？",
        answer="可以，您可以告诉我人数、到店时间、座位偏好、主菜偏好和备注需求。",
    ),
    FaqSuggestion(
        id=17,
        question="预约需要提供哪些信息？",
        answer="预约通常需要人数、到达时间、座位偏好、主菜偏好和其他备注需求。",
    ),
    FaqSuggestion(
        id=18,
        question="可以备注座位偏好吗？",
        answer="可以，您可以备注靠窗、安静、大厅等座位偏好。",
    ),
    FaqSuggestion(
        id=19,
        question="预约信息可以修改吗？",
        answer="可以，在最终确认前，您可以修改人数、时间、座位偏好或备注。",
    ),
    FaqSuggestion(
        id=20,
        question="预约前会再次确认吗？",
        answer="会的，收集完整预约信息后，需要和您二次确认，再继续处理预约。",
    ),
]
