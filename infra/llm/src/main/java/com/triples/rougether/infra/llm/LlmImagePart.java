package com.triples.rougether.infra.llm;

// 캡처 크기와 형식 검증은 호출자가 담당한다. 외부 URL 대신 전달받은 바이트만 사용한다.
public record LlmImagePart(byte[] content, String mimeType) {

    public LlmImagePart {
        if (mimeType == null || !mimeType.startsWith("image/")) {
            throw new IllegalArgumentException("이미지 MIME 타입이 필요합니다");
        }
        content = content.clone();
    }

    @Override
    public byte[] content() {
        return content.clone();
    }
}
