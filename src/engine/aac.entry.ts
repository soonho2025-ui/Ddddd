/** 소리 압축기(AAC)만 담은 따로 둔 파일. 'mediabunny'는 불러온 쪽이 넘긴 것을 쓴다(build.mjs의 host 참고). */
import { registerAacEncoder } from '@mediabunny/aac-encoder'; registerAacEncoder();
