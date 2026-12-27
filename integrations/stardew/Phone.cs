using System;
using System.Collections.Generic;
using Microsoft.Xna.Framework;
using Microsoft.Xna.Framework.Graphics;
using Microsoft.Xna.Framework.Input;
using StardewValley;
using StardewValley.Menus;

namespace EmeraldPresence;

internal sealed class Phone : IClickableMenu
{
    readonly TextBox input;
    readonly List<string> messages;
    readonly Func<string, bool> submit;
    readonly Rectangle send;
    int scroll;

    internal Phone(List<string> messages, Func<string, bool> submit)
        : base((Game1.uiViewport.Width-460)/2, (Game1.uiViewport.Height-Math.Min(640,Game1.uiViewport.Height))/2,
               460, Math.Min(640,Game1.uiViewport.Height), true)
    {
        this.messages = messages;
        this.submit = submit;
        input = new TextBox(Game1.content.Load<Texture2D>("LooseSprites/textBox"), null, Game1.smallFont, Game1.textColor)
        {
            X = xPositionOnScreen + 36, Y = yPositionOnScreen + height - 96,
            Width = 290, Text = "", textLimit = 500, Selected = true
        };
        send = new Rectangle(input.X+300, input.Y, 90, 54);
        input.OnEnterPressed += _ => Send();
    }

    void Send()
    {
        var text = input.Text.Trim();
        if (text.Length > 0 && submit(text))
        {
            input.Text = "";
            scroll = 0;
        }
        input.Selected = true;
    }

    public override void receiveScrollWheelAction(int direction)
        => scroll = Math.Max(0, scroll + Math.Sign(direction)*60);

    public override void receiveLeftClick(int x, int y, bool playSound = true)
    {
        if (send.Contains(x,y)) Send();
        else if (upperRightCloseButton.containsPoint(x,y)) exitThisMenu();
        else input.Update();
    }

    public override void receiveKeyPress(Keys key)
    {
        if (key == Keys.Escape) exitThisMenu();
    }

    protected override void cleanupBeforeExit()
    {
        input.Selected = false;
        base.cleanupBeforeExit();
    }

    public override void draw(SpriteBatch b)
    {
        int x = input.X, top = yPositionOnScreen+120;
        Game1.drawDialogueBox(xPositionOnScreen,yPositionOnScreen,width,height,false,true);
        var portrait = Game1.getCharacterFromName(YeXuan.Id)?.Portrait;
        if (portrait != null)
            b.Draw(portrait,new Rectangle(x,top-90,80,80),new Rectangle(0,0,64,64),Color.White);
        b.DrawString(Game1.dialogueFont,"叶瑄",new Vector2(x+96,top-68),Game1.textColor);
        var font = Game1.smallFont;
        var lines = new List<string>();
        foreach (var message in messages)
            lines.AddRange(Game1.parseText(message,font,378).Split('\n'));
        int dy = font.LineSpacing+4;
        int count = Math.Max(1,(input.Y-top-8)/dy);
        scroll = Math.Min(scroll,Math.Max(0,lines.Count-count)*dy);
        int first = Math.Max(0,lines.Count-count-scroll/dy);
        for(int i=0;i<count && first+i<lines.Count;i++)
            b.DrawString(font,lines[first+i],new Vector2(x,top+i*dy),Game1.textColor);
        input.Draw(b);
        drawTextureBox(b,send.X,send.Y,send.Width,send.Height,Color.White);
        b.DrawString(font,"发送",new Vector2(send.X+16,send.Y+12),Game1.textColor);
        base.draw(b);
        drawMouse(b);
    }
}
