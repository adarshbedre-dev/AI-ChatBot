#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <string.h>
#ifdef __AVR__
#include <avr/pgmspace.h>
#else
#ifndef PSTR
#define PSTR(s) (s)
#define strcmp_P strcmp
#define strncmp_P strncmp
#endif
#endif

#define SCREEN_WIDTH 128
#define SCREEN_HEIGHT 64
#define OLED_ADDR 0x3C
#define BTN_PIN 2
#define NUM_LEDS 4
const uint8_t LED_PINS[NUM_LEDS] = {7, 8, 9, 10};

Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, -1);

enum BotState : uint8_t {
  STATE_SLEEP,
  STATE_PEEK,
  STATE_WAKING_SLEEP,
  STATE_DISTURBED,
  STATE_READY,
  STATE_LISTENING,
  STATE_THINKING,
  STATE_SPEAKING,
  STATE_ACTION,
  STATE_ERROR
};

enum PersonaFace : uint8_t {
  FACE_PIPPO = 0,
  FACE_GIRLFRIEND = 1,
  FACE_TSUNDERE = 2,
  FACE_BRO = 3,
  FACE_MATURE = 4,
  FACE_COACH = 5,
  FACE_EXAM = 6
};

enum MoodFace : uint8_t {
  MOOD_NEUTRAL = 0,
  MOOD_HAPPY = 1,
  MOOD_SAD = 2,
  MOOD_TIRED = 3,
  MOOD_ANGRY = 4,
  MOOD_JEALOUS = 5,
  MOOD_PLAYFUL = 6,
  MOOD_BORED = 7,
  MOOD_SHY = 8
};

BotState currentState = STATE_SLEEP;
PersonaFace personaFace = FACE_PIPPO;
MoodFace moodFace = MOOD_NEUTRAL;
bool lastBtnState = HIGH;

#define RELEASE_COOLDOWN_MS 700UL
#define PRESS_DEBOUNCE_MS 30UL
#define THINKING_TIMEOUT_MS 18000UL
#define ACTION_HOLD_MS 2200UL

char serialBuf[68];
uint8_t serialIdx = 0;
char bodyBuf[48] = "";

int16_t curSlide = 0;     // 0 = centered big eyes, 100 = compact top eyes
int16_t targetSlide = 0;
bool needsRedraw = true;
bool mouthOpen = false;

unsigned long lastAnimMs = 0;
unsigned long nextBlinkMs = 2600;
unsigned long stateEnteredMs = 0;
uint8_t animPhase = 0;

unsigned long lastReleaseTime = 0;
unsigned long lastPressTime = 0;
bool ledStates[NUM_LEDS] = {false, false, false, false};
bool ledBlinks[NUM_LEDS] = {false, false, false, false};
bool ledChase = false;
uint8_t ledChaseIdx = 0;
unsigned long lastLedBlinkMs = 0;

void applyLedAction(int8_t idx, const char* act) {
  if (strcmp_P(act, PSTR("CHASE")) == 0) {
    ledChase = true;
    ledChaseIdx = 0;
    for (uint8_t i = 0; i < NUM_LEDS; i++) {
      ledBlinks[i] = false;
      ledStates[i] = (i == 0);
      digitalWrite(LED_PINS[i], ledStates[i] ? HIGH : LOW);
    }
    lastLedBlinkMs = millis();
    return;
  }
  ledChase = false;
  uint8_t start = (idx < 0) ? 0 : (uint8_t)idx;
  uint8_t end = (idx < 0) ? (NUM_LEDS - 1) : (uint8_t)idx;
  for (uint8_t i = start; i <= end; i++) {
    if (strcmp_P(act, PSTR("ON")) == 0) {
      ledBlinks[i] = false;
      ledStates[i] = true;
      digitalWrite(LED_PINS[i], HIGH);
    } else if (strcmp_P(act, PSTR("OFF")) == 0) {
      ledBlinks[i] = false;
      ledStates[i] = false;
      digitalWrite(LED_PINS[i], LOW);
    } else if (strcmp_P(act, PSTR("TOGGLE")) == 0) {
      ledBlinks[i] = false;
      ledStates[i] = !ledStates[i];
      digitalWrite(LED_PINS[i], ledStates[i] ? HIGH : LOW);
    } else if (strcmp_P(act, PSTR("BLINK")) == 0) {
      ledBlinks[i] = true;
      lastLedBlinkMs = millis();
    }
  }
}

static int16_t lerpInt(int16_t a, int16_t b, int16_t t) {
  return a + ((b - a) * t) / 100;
}

void printWrapped(const char* text, uint8_t maxCols, uint8_t maxRows) {
  uint8_t col = 0;
  uint8_t row = 0;
  const char* p = text;

  while (*p != '\0' && row < maxRows) {
    if (*p == '\n' || *p == '\t') {
      display.write('\n');
      col = 0;
      row++;
      p++;
      continue;
    }

    while (*p == ' ') {
      p++;
    }
    if (*p == '\0' || *p == '\n' || *p == '\t') {
      continue;
    }

    const char* wordStart = p;
    uint8_t wordLen = 0;
    while (*p != '\0' && *p != ' ' && *p != '\n' && *p != '\t') {
      p++;
      wordLen++;
    }

    if (col > 0 && (col + 1 + wordLen) > maxCols) {
      display.write('\n');
      col = 0;
      row++;
      if (row >= maxRows) {
        break;
      }
    }

    if (col > 0) {
      display.write(' ');
      col++;
    }

    for (uint8_t k = 0; k < wordLen; k++) {
      if (col >= maxCols) {
        display.write('\n');
        col = 0;
        row++;
        if (row >= maxRows) {
          break;
        }
      }
      display.write(wordStart[k]);
      col++;
    }
  }
}

void printCenteredSlice(
    const char* text, size_t totalLen, int16_t startY, uint8_t maxCols, uint8_t maxRows
) {
  size_t pos = 0;
  uint8_t row = 0;
  while (pos < totalLen && row < maxRows) {
    while (pos < totalLen && (text[pos] == ' ' || text[pos] == '\n' || text[pos] == '\t')) {
      pos++;
    }
    if (pos >= totalLen) break;

    size_t lineStart = pos;
    size_t lineEnd = pos;
    while (pos < totalLen) {
      while (pos < totalLen && text[pos] == ' ') pos++;
      if (pos >= totalLen || text[pos] == '\n' || text[pos] == '\t') break;
      size_t wordStart = pos;
      while (pos < totalLen && text[pos] != ' ' && text[pos] != '\n' && text[pos] != '\t') {
        pos++;
      }
      size_t candidateLen = pos - lineStart;
      if (candidateLen <= maxCols) {
        lineEnd = pos;
      } else {
        if (lineEnd == lineStart) {
          lineEnd = lineStart + maxCols;
        }
        pos = (lineEnd > wordStart) ? lineEnd : wordStart;
        break;
      }
    }

    uint8_t cols = (uint8_t)(lineEnd - lineStart);
    if (cols > 0) {
      int16_t x = (SCREEN_WIDTH - (int16_t)cols * 6) / 2;
      if (x < 4) x = 4;
      display.setCursor(x, startY + (int16_t)row * 9);
      for (size_t i = lineStart; i < lineEnd; i++) {
        display.write(text[i]);
      }
      row++;
    }
  }
}

void setBodyText(const char* msg) {
  strncpy(bodyBuf, msg, sizeof(bodyBuf) - 1);
  bodyBuf[sizeof(bodyBuf) - 1] = '\0';
}

void drawMiniHeart(int16_t cx, int16_t cy) {
  display.fillCircle(cx - 2, cy - 1, 2, SSD1306_WHITE);
  display.fillCircle(cx + 2, cy - 1, 2, SSD1306_WHITE);
  display.fillTriangle(cx - 4, cy, cx + 4, cy, cx, cy + 5, SSD1306_WHITE);
}

void drawEmoFrame() {
  display.clearDisplay();

  // Interpolate eye geometry smoothly between centered (0) and top (100)
  int16_t lx = lerpInt(22, 38, curSlide);
  int16_t rx = lerpInt(72, 74, curSlide);
  int16_t ey = lerpInt(15, 2, curSlide);
  int16_t ew = lerpInt(34, 16, curSlide);
  int16_t eh = lerpInt(34, 14, curSlide);
  int16_t er = lerpInt(8, 4, curSlide);

  int8_t dx = 0;
  int8_t dy = 0;
  int16_t lh = eh;
  int16_t rh = eh;

  if ((currentState == STATE_SLEEP || currentState == STATE_WAKING_SLEEP) && curSlide < 30) {
    if (animPhase == 5) {
      // Smoothly closing eyes as PIPPO falls asleep
      lh = 14;
      rh = 14;
      er = 5;
      dy = 2;
    } else {
      lh = 5;
      rh = 5;
      er = 2;
      dy = (animPhase % 2 == 0) ? 3 : 5;
    }
  } else if (currentState == STATE_PEEK && curSlide < 30) {
    // First tap: left eye stays shut, right eye peeks open!
    lh = 5;
    rh = (animPhase == 0) ? 24 : 14;
    dy = 1;
  } else if (currentState == STATE_DISTURBED && curSlide < 30) {
    // Annoyed sleepy wiggle when button is pressed while desktop is still loading
    lh = 14;
    rh = 14;
    er = 4;
    dy = 2;
    if (animPhase == 0) dx = -3;
    else if (animPhase == 1) dx = 3;
    else if (animPhase == 2) dx = -2;
    else dx = 0;
  } else if (currentState == STATE_READY && curSlide == 0) {
    if (animPhase == 1) {
      lh = 10;
      rh = 10;
    } else if (animPhase == 2) {
      lh = 3;
      rh = 3;
    } else if (animPhase == 3) {
      dx = -5;
    } else if (animPhase == 4) {
      dx = 5;
    } else if (animPhase == 5) {
      // Smoothly opening eyes when waking up
      lh = 16;
      rh = 16;
    }
  } else if (currentState == STATE_THINKING && curSlide < 30) {
    dy = -3;
    dx = (animPhase % 2 == 0) ? -5 : 5;
    // Slight curious squint on one eye while thinking
    if (animPhase % 2 == 0) {
      lh = (eh * 3) / 4;
    } else {
      rh = (eh * 3) / 4;
    }
  } else if (currentState == STATE_ACTION && curSlide >= 65) {
    dy = (animPhase % 2 == 0) ? 0 : -1;
  }

  int16_t ly = ey + (eh - lh) / 2 + dy;
  int16_t ry = ey + (eh - rh) / 2 + dy;

  bool isAwakeNeutral = (currentState == STATE_READY || currentState == STATE_THINKING);
  if (curSlide < 30 && isAwakeNeutral &&
      (personaFace == FACE_GIRLFRIEND || personaFace == FACE_COACH) && er < 12) {
    er = 12;
  }

  if (currentState == STATE_ACTION && curSlide >= 65) {
    // Centered happy ^ ^ confirmation eyes + cute smile
    int16_t mLy = 4 + dy;
    int16_t mRy = 4 + dy;
    display.fillRoundRect(34, mLy, 22, 15, 7, SSD1306_WHITE);
    display.fillCircle(45, mLy + 14, 10, SSD1306_BLACK);
    display.fillRoundRect(72, mRy, 22, 15, 7, SSD1306_WHITE);
    display.fillCircle(83, mRy + 14, 10, SSD1306_BLACK);
    display.fillRoundRect(58, 16, 12, 6, 3, SSD1306_WHITE);
    display.fillRect(58, 15, 12, 2, SSD1306_BLACK);
  } else {
    display.fillRoundRect(lx + dx, ly, ew, lh, er, SSD1306_WHITE);
    display.fillRoundRect(rx + dx, ry, ew, rh, er, SSD1306_WHITE);
  }

  // Mood emotion overlays on OLED when centered & awake
  if (isAwakeNeutral && curSlide < 30 && lh >= 12 && rh >= 12 && moodFace != MOOD_NEUTRAL) {
    if (moodFace == MOOD_HAPPY) {
      display.fillCircle(lx + dx + ew / 2, ly + lh + 2, ew / 2 + 2, SSD1306_BLACK);
      display.fillCircle(rx + dx + ew / 2, ry + rh + 2, ew / 2 + 2, SSD1306_BLACK);
      display.fillRoundRect(56 + dx, 52, 16, 6, 3, SSD1306_WHITE);
      display.fillRect(56 + dx, 51, 16, 2, SSD1306_BLACK);
    } else if (moodFace == MOOD_SAD) {
      display.fillTriangle(lx + dx, ly, lx + dx + ew, ly, lx + dx, ly + 11, SSD1306_BLACK);
      display.fillTriangle(rx + dx, ry, rx + dx + ew, ry, rx + dx + ew, ry + 11, SSD1306_BLACK);
      display.fillCircle(lx + dx + 5, ly + lh + 3, 2, SSD1306_WHITE);
      display.fillRoundRect(58 + dx, 55, 12, 4, 2, SSD1306_WHITE);
      display.fillRect(58 + dx, 57, 12, 3, SSD1306_BLACK);
    } else if (moodFace == MOOD_TIRED) {
      display.fillRect(lx + dx, ly, ew, lh / 2, SSD1306_BLACK);
      display.fillRect(rx + dx, ry, ew, rh / 2, SSD1306_BLACK);
      display.fillRoundRect(60 + dx, 54, 8, 2, 1, SSD1306_WHITE);
    } else if (moodFace == MOOD_ANGRY) {
      display.fillTriangle(lx + dx, ly, lx + dx + ew, ly, lx + dx + ew, ly + 11, SSD1306_BLACK);
      display.fillTriangle(rx + dx, ry, rx + dx + ew, ry, rx + dx, ry + 11, SSD1306_BLACK);
      display.fillRect(57 + dx, 54, 14, 2, SSD1306_WHITE);
    } else if (moodFace == MOOD_JEALOUS) {
      display.fillRect(lx + dx, ly, ew, lh / 3, SSD1306_BLACK);
      display.fillRect(rx + dx, ry, ew, rh / 3, SSD1306_BLACK);
      display.fillTriangle(lx + dx, ly, lx + dx + ew, ly, lx + dx + ew, ly + 7, SSD1306_BLACK);
      display.fillTriangle(rx + dx, ry, rx + dx + ew, ry, rx + dx, ry + 7, SSD1306_BLACK);
      display.fillRect(59 + dx, 53, 10, 2, SSD1306_WHITE);
    } else if (moodFace == MOOD_PLAYFUL) {
      display.fillRect(rx + dx, ry + 4, ew, rh - 10, SSD1306_BLACK);
      display.fillRoundRect(58 + dx, 53, 12, 4, 2, SSD1306_WHITE);
      display.fillRect(58 + dx, 52, 12, 2, SSD1306_BLACK);
    } else if (moodFace == MOOD_BORED) {
      display.fillRect(lx + dx, ly, ew, (lh * 2) / 5, SSD1306_BLACK);
      display.fillRect(rx + dx, ry, ew, (rh * 2) / 5, SSD1306_BLACK);
      display.fillRect(58 + dx, 54, 12, 2, SSD1306_WHITE);
    } else if (moodFace == MOOD_SHY) {
      display.fillRect(lx + dx + 3, ey + eh + 4, 8, 2, SSD1306_WHITE);
      display.fillRect(rx + dx + ew - 11, ey + eh + 4, 8, 2, SSD1306_WHITE);
      display.fillRoundRect(60 + dx, 53, 8, 3, 1, SSD1306_WHITE);
    }
  }

  // Character-specific OLED face styling (FACE_PIPPO stays untouched)
  if (personaFace != FACE_PIPPO && isAwakeNeutral && curSlide < 30 && lh >= 12 && rh >= 12) {
    if (personaFace == FACE_GIRLFRIEND) {
      int8_t bob = (animPhase % 2 == 0) ? 0 : -2;
      drawMiniHeart(11, 13 + bob);
      drawMiniHeart(116, 13 - bob);
      display.fillRoundRect(58 + dx, 52, 12, 5, 2, SSD1306_WHITE);
      display.fillRect(58 + dx, 51, 12, 2, SSD1306_BLACK);
    } else if (personaFace == FACE_TSUNDERE) {
      if (currentState == STATE_READY) {
        display.fillTriangle(lx + dx, ly, lx + dx + ew, ly, lx + dx + ew, ly + 7, SSD1306_BLACK);
        display.fillTriangle(rx + dx, ry, rx + dx + ew, ry, rx + dx, ry + 7, SSD1306_BLACK);
      }
      display.fillRect(lx + dx + 3, ey + eh + 4, 8, 2, SSD1306_WHITE);
      display.fillRect(rx + dx + ew - 11, ey + eh + 4, 8, 2, SSD1306_WHITE);
      display.fillRoundRect(60 + dx, 53, 8, 2, 1, SSD1306_WHITE);
    } else if (personaFace == FACE_BRO) {
      display.fillRoundRect(lx + dx + 3, ly + 5, ew - 6, lh - 11, 3, SSD1306_BLACK);
      display.fillRoundRect(rx + dx + 3, ry + 5, ew - 6, rh - 11, 3, SSD1306_BLACK);
      display.fillRect(lx + dx + ew - 1, ly + 4, (rx - (lx + ew)) + 2, 4, SSD1306_WHITE);
      display.drawFastHLine(59 + dx, 54, 8, SSD1306_WHITE);
      display.drawPixel(67 + dx, 53, SSD1306_WHITE);
    } else if (personaFace == FACE_MATURE) {
      display.fillRect(lx + dx, ly, ew, lh / 3, SSD1306_BLACK);
      display.fillRect(rx + dx, ry, ew, rh / 3, SSD1306_BLACK);
      display.fillRect(58 + dx, 54, 12, 2, SSD1306_WHITE);
    } else if (personaFace == FACE_COACH) {
      display.fillCircle(116, 12, 2, SSD1306_WHITE);
      display.drawFastHLine(112, 12, 9, SSD1306_WHITE);
      display.drawFastVLine(116, 8, 9, SSD1306_WHITE);
      display.fillRoundRect(57 + dx, 52, 14, 5, 2, SSD1306_WHITE);
      display.fillRect(57 + dx, 51, 14, 2, SSD1306_BLACK);
    } else if (personaFace == FACE_EXAM) {
      // Friendly attentive evaluation smile + bright pupils feel
      display.fillRoundRect(57 + dx, 52, 14, 5, 2, SSD1306_WHITE);
      display.fillRect(57 + dx, 51, 14, 2, SSD1306_BLACK);
    }
  } else if (curSlide >= 65 && (currentState == STATE_LISTENING || currentState == STATE_SPEAKING)) {
    if (personaFace == FACE_GIRLFRIEND) {
      drawMiniHeart(119, 8);
    } else if (personaFace == FACE_BRO) {
      display.fillRect(lx + ew - 1, ey + 3, (rx - (lx + ew)) + 2, 3, SSD1306_WHITE);
    }
  }

  // Cute eye expression overlays when centered
  if ((currentState == STATE_SLEEP || currentState == STATE_WAKING_SLEEP) &&
      curSlide < 30 && animPhase != 5) {
    // Soft sleeping mouth + floating Zzz animation
    display.fillRoundRect(61, 47 + (dy / 2), 6, 2, 1, SSD1306_WHITE);
    display.setTextColor(SSD1306_WHITE);
    display.setTextSize(1);
    display.setTextWrap(false);
    if (animPhase == 0 || animPhase == 1) {
      display.setCursor(105, 16);
      display.print('z');
    }
    if (animPhase == 1 || animPhase == 2) {
      display.setCursor(113, 6);
      display.print('Z');
    }
  } else if (currentState == STATE_PEEK && curSlide < 30) {
    // Cute tiny surprised mouth while peeking one eye
    display.fillCircle(64, 49, 2, SSD1306_WHITE);
  } else if (currentState == STATE_DISTURBED && curSlide < 30) {
    // Grumpy > < brow cutouts + annoyed mouth
    display.fillTriangle(lx + dx, ly, lx + dx + ew, ly, lx + dx + ew, ly + 8, SSD1306_BLACK);
    display.fillTriangle(rx + dx, ry, rx + dx + ew, ry, rx + dx, ry + 8, SSD1306_BLACK);
    display.fillRoundRect(58 + dx, 48, 12, 2, 1, SSD1306_WHITE);
  } else if (currentState == STATE_THINKING && curSlide < 30) {
    // Subtle angled thinking brow on the squinted eye
    if (animPhase % 2 == 0) {
      display.fillTriangle(lx + dx, ly, lx + dx + ew, ly, lx + dx, ly + 6, SSD1306_BLACK);
    } else {
      display.fillTriangle(rx + dx, ry, rx + dx + ew, ry, rx + dx + ew, ry + 6, SSD1306_BLACK);
    }
    // 3 animated thinking dots along the bottom
    for (uint8_t d = 0; d < 3; d++) {
      uint8_t dotR = (d == (animPhase % 3)) ? 3 : 1;
      display.fillCircle(52 + d * 12, 57, dotR, SSD1306_WHITE);
    }
  } else if (currentState == STATE_ERROR && curSlide < 30) {
    // Slanted sad/oops brows
    display.fillTriangle(lx, ly, lx + ew, ly, lx + ew, ly + 8, SSD1306_BLACK);
    display.fillTriangle(rx, ry, rx + ew, ry, rx, ry + 8, SSD1306_BLACK);
    display.setTextColor(SSD1306_WHITE);
    display.setTextSize(1);
    display.setTextWrap(false);
    display.setCursor(0, 54);
    printWrapped(bodyBuf, 21, 1);
  }

  // Lower content area once eyes have slid near top
  if (curSlide >= 65) {
    if (currentState == STATE_LISTENING) {
      // Animated cute voice bars + Listening label
      uint8_t base = animPhase % 4;
      for (uint8_t b = 0; b < 5; b++) {
        uint8_t bh = 6 + (((b + base) % 3) * 6);
        int16_t bx = 46 + b * 8;
        int16_t by = 36 - bh / 2;
        display.fillRoundRect(bx, by, 4, bh, 2, SSD1306_WHITE);
      }
      display.setTextColor(SSD1306_WHITE);
      display.setTextSize(1);
      display.setTextWrap(false);
      display.setCursor(28, 52);
      display.print(F("Listening..."));
    } else if (currentState == STATE_SPEAKING) {
      // Tiny animated talking mouth between top eyes
      if (mouthOpen) {
        display.fillRoundRect(59, 7, 10, 6, 3, SSD1306_WHITE);
      } else {
        display.fillRoundRect(60, 10, 8, 2, 1, SSD1306_WHITE);
      }
      // Live voice-synced subtitle trail
      display.setTextColor(SSD1306_WHITE);
      display.setTextSize(1);
      display.setTextWrap(false);
      display.setCursor(0, 22);
      printWrapped(bodyBuf, 21, 4);
    } else if (currentState == STATE_ACTION) {
      display.setTextColor(SSD1306_WHITE);
      display.setTextSize(1);
      display.setTextWrap(false);
      printCenteredSlice(bodyBuf, strlen(bodyBuf), 34, 18, 2);
    }
  }

  display.display();
}

void transitionTo(BotState nextState, const char* msg) {
  BotState prevState = currentState;
  bool stateChanged = (nextState != currentState);
  currentState = nextState;

  if (nextState == STATE_LISTENING || nextState == STATE_SPEAKING || nextState == STATE_ACTION) {
    targetSlide = 100;
  } else {
    targetSlide = 0;
  }

  if (msg != nullptr) {
    setBodyText(msg);
  }

  if (nextState == STATE_SPEAKING) {
    mouthOpen = !mouthOpen;
    needsRedraw = true;
  } else if (stateChanged) {
    lastAnimMs = millis();
    stateEnteredMs = lastAnimMs;
    if (nextState == STATE_READY &&
        (prevState == STATE_SLEEP || prevState == STATE_WAKING_SLEEP ||
         prevState == STATE_PEEK || prevState == STATE_DISTURBED)) {
      animPhase = 5; // Half-open wake frame
      nextBlinkMs = lastAnimMs + 2400;
    } else if (nextState == STATE_SLEEP) {
      animPhase = 5; // Half-closed falling-asleep frame
    } else {
      animPhase = 0;
      if (nextState == STATE_READY) {
        nextBlinkMs = lastAnimMs + 2400;
      }
    }
    needsRedraw = true;
  } else if (nextState == STATE_DISTURBED) {
    animPhase = 0;
    lastAnimMs = millis();
    needsRedraw = true;
  } else if (nextState == STATE_ACTION) {
    stateEnteredMs = millis();
    needsRedraw = true;
  }
}

void handleSerialCommand(char* line) {
  char* sep = strchr(line, '|');
  if (sep == nullptr) {
    return;
  }
  *sep = '\0';
  const char* status = line;
  const char* msg = sep + 1;
  while (*status == ' ') status++;
  while (*msg == ' ') msg++;
  if (*status == '\0') {
    return;
  }

  if (strcmp_P(status, PSTR("READY")) == 0) {
    transitionTo(STATE_READY, "");
  } else if (strcmp_P(status, PSTR("BOOTING")) == 0) {
    transitionTo(STATE_WAKING_SLEEP, "");
  } else if (strcmp_P(status, PSTR("THINKING")) == 0) {
    transitionTo(STATE_THINKING, "");
  } else if (strcmp_P(status, PSTR("SPEAKING")) == 0) {
    transitionTo(STATE_SPEAKING, msg);
  } else if (strcmp_P(status, PSTR("ACTION")) == 0) {
    transitionTo(STATE_ACTION, msg);
  } else if (strcmp_P(status, PSTR("PERSONA")) == 0) {
    int p = atoi(msg);
    if (p >= 0 && p <= 6) {
      personaFace = (PersonaFace)p;
      needsRedraw = true;
    }
  } else if (strcmp_P(status, PSTR("ERROR")) == 0) {
    transitionTo(STATE_ERROR, msg);
  } else if (strcmp_P(status, PSTR("SLEEP")) == 0 || strcmp_P(status, PSTR("OFFLINE")) == 0) {
    transitionTo(STATE_SLEEP, "");
  } else if (strcmp_P(status, PSTR("LED")) == 0) {
    if (strncmp_P(msg, PSTR("MASK:"), 5) == 0) {
      const char* m = msg + 5;
      ledChase = false;
      for (uint8_t i = 0; i < NUM_LEDS && m[i] != '\0'; i++) {
        char ch = m[i];
        if (ch == '1') {
          ledBlinks[i] = false;
          ledStates[i] = true;
          digitalWrite(LED_PINS[i], HIGH);
        } else if (ch == '0') {
          ledBlinks[i] = false;
          ledStates[i] = false;
          digitalWrite(LED_PINS[i], LOW);
        } else if (ch == 'B') {
          ledBlinks[i] = true;
          lastLedBlinkMs = millis();
        } else if (ch == 'T') {
          ledBlinks[i] = false;
          ledStates[i] = !ledStates[i];
          digitalWrite(LED_PINS[i], ledStates[i] ? HIGH : LOW);
        }
      }
    } else {
      const char* colon = strchr(msg, ':');
      if (colon != nullptr) {
        int8_t idx = -1;
        if (msg[0] >= '1' && msg[0] <= '4' && (msg + 1) == colon) {
          idx = (int8_t)(msg[0] - '1');
        }
        applyLedAction(idx, colon + 1);
      } else {
        applyLedAction(-1, msg);
      }
    }
  } else if (strcmp_P(status, PSTR("MOOD")) == 0) {
    if (strcmp_P(msg, PSTR("HAPPY")) == 0 || strcmp_P(msg, PSTR("EXCITED")) == 0) moodFace = MOOD_HAPPY;
    else if (strcmp_P(msg, PSTR("SAD")) == 0) moodFace = MOOD_SAD;
    else if (strcmp_P(msg, PSTR("TIRED")) == 0) moodFace = MOOD_TIRED;
    else if (strcmp_P(msg, PSTR("ANGRY")) == 0 || strcmp_P(msg, PSTR("ANNOYED")) == 0) moodFace = MOOD_ANGRY;
    else if (strcmp_P(msg, PSTR("JEALOUS")) == 0) moodFace = MOOD_JEALOUS;
    else if (strcmp_P(msg, PSTR("PLAYFUL")) == 0 || strcmp_P(msg, PSTR("CURIOUS")) == 0) moodFace = MOOD_PLAYFUL;
    else if (strcmp_P(msg, PSTR("BORED")) == 0 || strcmp_P(msg, PSTR("PHILOSOPHICAL")) == 0) moodFace = MOOD_BORED;
    else if (strcmp_P(msg, PSTR("SHY")) == 0) moodFace = MOOD_SHY;
    else moodFace = MOOD_NEUTRAL;
    needsRedraw = true;
  }
}

void updateAnimations(unsigned long now) {
  // Smooth ease-out slide toward target position
  if (curSlide != targetSlide) {
    if (now - lastAnimMs >= 20) {
      int16_t diff = targetSlide - curSlide;
      int16_t step;
      if (diff > 0) {
        step = (diff + 1) / 2;
        if (step < 18) step = 18;
        if (step > diff) step = diff;
      } else {
        step = (diff - 1) / 2;
        if (step > -18) step = -18;
        if (step < diff) step = diff;
      }
      curSlide += step;
      lastAnimMs = now;
      needsRedraw = true;
    }
    return;
  }

  // State-specific idle/active animations
  if (currentState == STATE_SLEEP || currentState == STATE_WAKING_SLEEP) {
    if (animPhase == 5 && (now - lastAnimMs >= 90)) {
      animPhase = 0;
      lastAnimMs = now;
      needsRedraw = true;
    } else if (animPhase != 5 && (now - lastAnimMs >= 650)) {
      animPhase = (animPhase + 1) % 4;
      lastAnimMs = now;
      needsRedraw = true;
    }
  } else if (currentState == STATE_PEEK) {
    if (animPhase == 0 && (now - lastAnimMs >= 520)) {
      animPhase = 1;
      lastAnimMs = now;
      needsRedraw = true;
    } else if (animPhase == 1 && (now - lastAnimMs >= 140)) {
      transitionTo(STATE_WAKING_SLEEP, "");
    }
  } else if (currentState == STATE_DISTURBED) {
    if (now - lastAnimMs >= 160) {
      if (animPhase < 3) {
        animPhase++;
        lastAnimMs = now;
        needsRedraw = true;
      } else {
        transitionTo(STATE_WAKING_SLEEP, "");
      }
    }
  } else if (currentState == STATE_READY) {
    if (animPhase == 5 && (now - lastAnimMs >= 90)) {
      animPhase = 0;
      nextBlinkMs = now + 2400;
      lastAnimMs = now;
      needsRedraw = true;
    } else if (animPhase == 0) {
      if (now >= nextBlinkMs) {
        animPhase = 1;
        lastAnimMs = now;
        needsRedraw = true;
      }
    } else if (animPhase == 1 && (now - lastAnimMs >= 60)) {
      animPhase = 2;
      lastAnimMs = now;
      needsRedraw = true;
    } else if (animPhase == 2 && (now - lastAnimMs >= 80)) {
      // After blinking, occasionally glance left or right
      uint8_t roll = (uint8_t)(now % 5);
      if (roll == 0) {
        animPhase = 3;
      } else if (roll == 1) {
        animPhase = 4;
      } else {
        animPhase = 0;
        nextBlinkMs = now + 2400 + (now % 1600);
      }
      lastAnimMs = now;
      needsRedraw = true;
    } else if ((animPhase == 3 || animPhase == 4) && (now - lastAnimMs >= 700)) {
      animPhase = 0;
      nextBlinkMs = now + 2200 + (now % 1500);
      lastAnimMs = now;
      needsRedraw = true;
    }
  } else if (currentState == STATE_LISTENING) {
    if (now - lastAnimMs >= 180) {
      animPhase = (animPhase + 1) % 4;
      lastAnimMs = now;
      needsRedraw = true;
    }
  } else if (currentState == STATE_THINKING) {
    if (now - stateEnteredMs >= THINKING_TIMEOUT_MS) {
      transitionTo(STATE_READY, "");
      return;
    }
    if (now - lastAnimMs >= 320) {
      animPhase = (animPhase + 1) % 6;
      lastAnimMs = now;
      needsRedraw = true;
    }
  } else if (currentState == STATE_ACTION) {
    if (now - stateEnteredMs >= ACTION_HOLD_MS) {
      transitionTo(STATE_READY, "");
      return;
    }
    if (now - lastAnimMs >= 450) {
      animPhase = (animPhase + 1) % 2;
      lastAnimMs = now;
      needsRedraw = true;
    }
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(BTN_PIN, INPUT_PULLUP); // External 10k pull-up + internal pull-up + 100uF cap to GND
  for (uint8_t i = 0; i < NUM_LEDS; i++) {
    pinMode(LED_PINS[i], OUTPUT);
    digitalWrite(LED_PINS[i], LOW);
  }

  if (!display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR)) {
    while (true); // Halt if OLED not detected
  }
  Wire.setClock(100000); // Steady 100kHz I2C prevents breadboard bottom-right pixel noise
  display.ssd1306_command(SSD1306_SETCONTRAST);
  display.ssd1306_command(0x9F);

  // Wait up to 1.5s on cold boot for the 100uF capacitor to charge HIGH
  unsigned long bootStart = millis();
  while (digitalRead(BTN_PIN) == LOW && (millis() - bootStart < 1500)) {
    delay(10);
  }
  lastBtnState = digitalRead(BTN_PIN);
  lastReleaseTime = millis();
  nextBlinkMs = lastReleaseTime + 2500;

  drawEmoFrame();
}

void loop() {
  bool currentBtn = digitalRead(BTN_PIN);
  unsigned long now = millis();

  if (now - lastLedBlinkMs >= 300) {
    bool anyActive = ledChase;
    for (uint8_t i = 0; i < NUM_LEDS; i++) {
      if (ledBlinks[i]) anyActive = true;
    }
    if (anyActive) {
      lastLedBlinkMs = now;
      if (ledChase) {
        ledChaseIdx = (ledChaseIdx + 1) % NUM_LEDS;
        for (uint8_t i = 0; i < NUM_LEDS; i++) {
          ledStates[i] = (i == ledChaseIdx);
          digitalWrite(LED_PINS[i], ledStates[i] ? HIGH : LOW);
        }
      } else {
        for (uint8_t i = 0; i < NUM_LEDS; i++) {
          if (ledBlinks[i]) {
            ledStates[i] = !ledStates[i];
            digitalWrite(LED_PINS[i], ledStates[i] ? HIGH : LOW);
          }
        }
      }
    }
  }

  // Only allow press if cooldown after last release has finished
  if (lastBtnState == HIGH && currentBtn == LOW &&
      (now - lastReleaseTime > RELEASE_COOLDOWN_MS)) {
    lastBtnState = LOW;
    lastPressTime = now;
    if (currentState == STATE_SLEEP) {
      Serial.println(F("WAKE"));
      transitionTo(STATE_PEEK, "");
    } else if (currentState == STATE_PEEK ||
               currentState == STATE_WAKING_SLEEP ||
               currentState == STATE_DISTURBED) {
      // Button pressed while desktop is still loading: disturbed from sleep, not waking
      transitionTo(STATE_DISTURBED, "");
    } else {
      Serial.println(F("BTN_DOWN"));
      transitionTo(STATE_LISTENING, "");
    }
  } else if (lastBtnState == LOW && currentBtn == HIGH &&
             (now - lastPressTime > PRESS_DEBOUNCE_MS)) {
    lastBtnState = HIGH;
    lastReleaseTime = now;
    if (currentState == STATE_LISTENING) {
      Serial.println(F("BTN_UP"));
      transitionTo(STATE_THINKING, "");
    }
  }

  // Listen for Status Updates from Laptop (prioritized over idle animation)
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n') {
      serialBuf[serialIdx] = '\0';
      handleSerialCommand(serialBuf);
      serialIdx = 0;
    } else if (c != '\r' && serialIdx < (sizeof(serialBuf) - 1)) {
      serialBuf[serialIdx++] = c;
    }
  }

  if (!Serial.available()) {
    updateAnimations(millis());
  }

  if (needsRedraw && !Serial.available()) {
    needsRedraw = false;
    drawEmoFrame();
  }
}
